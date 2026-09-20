// Puente en vivo de Atlas AI para ArcGIS Pro.
//
// Atlas (proceso externo) deja peticiones JSON en <ATLAS_AI_HOME o ~/.atlasai>/arcgis/queue/<id>.json:
//   { "action": "load_layers", "paths": [...], "map": null | "Nombre", "layer_names": [...], "zoom": true }
// "action" despacha entre: load_layers (por defecto, compat con el protocolo original), set_symbology,
// set_labels, save_project, create_layout, close_pro. Este modulo las lee cada ~1.5 s, las aplica sobre la
// sesion ACTIVA de Pro y escribe results/<id>.json. Ademas mantiene heartbeat.json para que Atlas sepa que
// el puente esta vivo. No hace falta crear ni elegir un proyecto: se usa el que el usuario tenga abierto.

using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Threading;
using System.Threading.Tasks;
using ArcGIS.Core.CIM;
using ArcGIS.Core.Geometry;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Core.Events;
using ArcGIS.Desktop.Core.Geoprocessing;
using ArcGIS.Desktop.Framework;
using ArcGIS.Desktop.Framework.Contracts;
using ArcGIS.Desktop.Framework.Threading.Tasks;
using ArcGIS.Desktop.Layouts;
using ArcGIS.Desktop.Mapping;

namespace AtlasBridge
{
    internal class Request
    {
        // Comun a todas las acciones.
        [JsonPropertyName("action")] public string Action { get; set; } = "load_layers";
        [JsonPropertyName("map")] public string Map { get; set; }
        // Sesion de Pro a la que va dirigida la peticion (si hay varias abiertas); null = cualquiera.
        [JsonPropertyName("pid")] public int? Pid { get; set; }

        // load_layers
        [JsonPropertyName("paths")] public List<string> Paths { get; set; } = new List<string>();
        [JsonPropertyName("layer_names")] public List<string> LayerNames { get; set; } = new List<string>();
        [JsonPropertyName("zoom")] public bool Zoom { get; set; } = true;

        // set_symbology / set_labels: capa destino dentro del mapa.
        [JsonPropertyName("layer")] public string Layer { get; set; }

        // set_symbology
        [JsonPropertyName("fill_color")] public List<int> FillColor { get; set; }
        [JsonPropertyName("outline_color")] public List<int> OutlineColor { get; set; }
        [JsonPropertyName("outline_width")] public double? OutlineWidth { get; set; }
        [JsonPropertyName("field")] public string Field { get; set; }
        [JsonPropertyName("field_colors")] public Dictionary<string, List<int>> FieldColors { get; set; }

        // set_labels
        [JsonPropertyName("enabled")] public bool Enabled { get; set; } = true;
        [JsonPropertyName("label_field")] public string LabelField { get; set; }
        [JsonPropertyName("font_size")] public double FontSize { get; set; } = 10;
        [JsonPropertyName("text_color")] public List<int> TextColor { get; set; }

        // create_layout / add_map_surround / add_layout_text
        [JsonPropertyName("layout_name")] public string LayoutName { get; set; }
        [JsonPropertyName("page_width")] public double PageWidth { get; set; } = 29.7;
        [JsonPropertyName("page_height")] public double PageHeight { get; set; } = 21.0;
        [JsonPropertyName("page_units")] public string PageUnits { get; set; } = "Centimeters";

        // add_map_surround
        [JsonPropertyName("surround_type")] public string SurroundType { get; set; }
        [JsonPropertyName("map_frame")] public string MapFrame { get; set; }

        // add_map_surround / add_layout_text: posicion y tamano en pagina (unidades del layout); si se
        // omiten se usa una posicion por defecto segun el tipo de elemento.
        [JsonPropertyName("x")] public double? X { get; set; }
        [JsonPropertyName("y")] public double? Y { get; set; }
        [JsonPropertyName("width")] public double? Width { get; set; }
        [JsonPropertyName("height")] public double? Height { get; set; }

        // add_layout_text
        [JsonPropertyName("text")] public string Text { get; set; }

        // add_map_grid
        [JsonPropertyName("grid_type")] public string GridType { get; set; }
        [JsonPropertyName("grid_spacing")] public double? GridSpacing { get; set; }
        [JsonPropertyName("grid_name")] public string GridName { get; set; }

        // close_pro
        [JsonPropertyName("save")] public bool Save { get; set; } = false;
    }

    internal class Added
    {
        [JsonPropertyName("data")] public string Data { get; set; }
        [JsonPropertyName("layer")] public string Layer { get; set; }
    }

    internal class Failed
    {
        [JsonPropertyName("data")] public string Data { get; set; }
        [JsonPropertyName("error")] public string Error { get; set; }
    }

    internal class Result
    {
        [JsonPropertyName("id")] public string Id { get; set; }
        [JsonPropertyName("action")] public string Action { get; set; }
        [JsonPropertyName("map")] public string Map { get; set; }
        [JsonPropertyName("project")] public string Project { get; set; }
        [JsonPropertyName("layer")] public string Layer { get; set; }
        [JsonPropertyName("layout")] public string Layout { get; set; }
        [JsonPropertyName("added")] public List<Added> Added { get; set; } = new List<Added>();
        [JsonPropertyName("errors")] public List<Failed> Errors { get; set; } = new List<Failed>();
        [JsonPropertyName("ok")] public bool Ok { get; set; }
        [JsonPropertyName("message")] public string Message { get; set; }
    }

    internal class Module1 : Module
    {
        private static Module1 _this;
        public static Module1 Current => _this ??= (Module1)FrameworkApplication.FindModule("AtlasBridge_Module");

        private static readonly string[] LasExts = { ".las", ".laz", ".zlas" };
        private Timer _timer;
        private Timer _beatTimer;
        private int _busy;
        private volatile string _projectPath;
        private long _started;
        private string _dir;

        protected override bool Initialize()
        {
            var home = Environment.GetEnvironmentVariable("ATLAS_AI_HOME");
            if (string.IsNullOrWhiteSpace(home))
                home = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".atlasai");
            _dir = Path.Combine(home, "arcgis");
            Directory.CreateDirectory(Path.Combine(_dir, "queue"));
            Directory.CreateDirectory(Path.Combine(_dir, "heartbeats"));
            try { _started = new DateTimeOffset(System.Diagnostics.Process.GetCurrentProcess().StartTime).ToUnixTimeSeconds(); }
            catch { _started = DateTimeOffset.UtcNow.ToUnixTimeSeconds(); }
            Directory.CreateDirectory(Path.Combine(_dir, "results"));
            // El latido es INDEPENDIENTE del trabajo: si una peticion se cuelga (p. ej. Pro cambia de proyecto o muestra un
            // dialogo modal) Atlas sigue viendo que el puente esta vivo. Solo lee estado cacheado, nunca la API de Pro.
            _projectPath = null;
            try { _projectPath = Project.Current?.Path; } catch { /* aun no hay proyecto */ }
            ProjectOpenedEvent.Subscribe(args => { _projectPath = args?.Project?.Path; });
            ProjectClosedEvent.Subscribe(_ => { _projectPath = null; });
            _beatTimer = new Timer(_ => Heartbeat(), null, 0, 1500);
            _timer = new Timer(_ => { var _t = TickAsync(); }, null, 2000, 1500);
            Log("puente iniciado en " + _dir);
            return true;
        }

        protected override void Uninitialize()
        {
            _timer?.Dispose();
            _timer = null;
            _beatTimer?.Dispose();
            _beatTimer = null;
            try { File.Delete(HeartbeatFile()); } catch { /* nada */ }
        }

        private void Log(string text)
        {
            try { File.AppendAllText(Path.Combine(_dir, "bridge.log"), DateTime.Now.ToString("s") + " " + text + Environment.NewLine); }
            catch { /* el log nunca debe romper Pro */ }
        }

        private async Task TickAsync()
        {
            if (Interlocked.Exchange(ref _busy, 1) == 1) return;
            try
            {
                var files = Directory.GetFiles(Path.Combine(_dir, "queue"), "*.json").OrderBy(f => f, StringComparer.Ordinal).ToList();
                foreach (var file in files)
                {
                    // Vigilante: una peticion colgada no debe bloquear el puente para siempre.
                    var work = HandleAsync(file);
                    if (await Task.WhenAny(work, Task.Delay(TimeSpan.FromSeconds(90))) != work)
                    {
                        Log("peticion sin respuesta en 90 s, se abandona: " + file);
                        WriteResult(new Result
                        {
                            Id = Path.GetFileNameWithoutExtension(file),
                            Errors = { new Failed { Data = "", Error = "ArcGIS Pro no respondio en 90 s (dialogo abierto o cambio de proyecto)." } },
                        });
                    }
                }
            }
            catch (Exception ex) { Log("tick: " + ex); }
            finally { Interlocked.Exchange(ref _busy, 0); }
        }

        private string HeartbeatFile() => Path.Combine(_dir, "heartbeats", Environment.ProcessId + ".json");

        private void Heartbeat()
        {
            try
            {
                var beat = new Dictionary<string, object>
                {
                    ["time"] = DateTimeOffset.UtcNow.ToUnixTimeSeconds(),
                    ["pid"] = Environment.ProcessId,
                    ["started"] = _started,
                    ["project"] = _projectPath,
                    ["busy"] = Volatile.Read(ref _busy) == 1,
                    ["version"] = "1.3.0",
                };
                File.WriteAllText(HeartbeatFile(), JsonSerializer.Serialize(beat));
            }
            catch { /* el latido nunca debe romper Pro */ }
        }

        private async Task HandleAsync(string file)
        {
            var id = Path.GetFileNameWithoutExtension(file);
            var result = new Result { Id = id };
            Request req;
            try
            {
                req = JsonSerializer.Deserialize<Request>(File.ReadAllText(file));
                if (req.Pid.HasValue && req.Pid.Value != Environment.ProcessId) return;   // es de otra sesion de Pro: no se toca
                File.Delete(file);   // se consume antes de procesar: nunca se ejecuta dos veces
            }
            catch (Exception ex)
            {
                result.Errors.Add(new Failed { Data = file, Error = "peticion ilegible: " + ex.Message });
                try { File.Move(file, file + ".bad", true); } catch { /* nada */ }
                WriteResult(result);
                return;
            }

            result.Action = string.IsNullOrWhiteSpace(req.Action) ? "load_layers" : req.Action;
            try
            {
                result.Project = Project.Current?.Path;
                switch (result.Action)
                {
                    case "load_layers": await HandleLoadLayersAsync(req, result); break;
                    case "zoom_to_layer": await HandleZoomToLayerAsync(req, result); break;
                    case "set_symbology": await HandleSetSymbologyAsync(req, result); break;
                    case "set_labels": await HandleSetLabelsAsync(req, result); break;
                    case "save_project": await HandleSaveProjectAsync(req, result); break;
                    case "create_layout": await HandleCreateLayoutAsync(req, result); break;
                    case "add_map_surround": await HandleAddMapSurroundAsync(req, result); break;
                    case "add_layout_text": await HandleAddLayoutTextAsync(req, result); break;
                    case "add_map_grid": await HandleAddMapGridAsync(req, result); break;
                    case "close_pro": await HandleCloseProAsync(req, result); return;   // ya escribio y cierra Pro
                    default: throw new InvalidOperationException("Accion desconocida: " + result.Action);
                }
            }
            catch (Exception ex)
            {
                result.Errors.Add(new Failed { Data = "", Error = ex.Message });
            }
            WriteResult(result);
            Log(id + " (" + result.Action + "): ok=" + result.Ok + " capa(s)=" + result.Added.Count + " error(es)=" + result.Errors.Count);
        }

        private static void RequireProject()
        {
            if (Project.Current == null)
                throw new InvalidOperationException("No hay ningun proyecto abierto en ArcGIS Pro: abre o crea uno (vacio sirve) y vuelve a intentarlo.");
        }

        // El Timer de TickAsync corre en un hilo del ThreadPool, no en el hilo de UI de Pro. QueuedTask.Run
        // (el "MCT") alcanza para CIM/capas, pero Project.SaveAsync, la creacion de panes de layout y el
        // cierre de la aplicacion exigen el hilo de UI real: sin esto fallan con "Needs to run on the GUI
        // thread." o "a different thread owns it.".
        private static Task<T> RunOnUiThreadAsync<T>(Func<Task<T>> action)
        {
            var dispatcher = System.Windows.Application.Current?.Dispatcher;
            if (dispatcher == null || dispatcher.CheckAccess()) return action();
            return dispatcher.InvokeAsync(action).Task.Unwrap();
        }

        private static Task RunOnUiThreadAsync(Action action)
        {
            var dispatcher = System.Windows.Application.Current?.Dispatcher;
            if (dispatcher == null || dispatcher.CheckAccess())
            {
                action();
                return Task.CompletedTask;
            }
            return dispatcher.InvokeAsync(action).Task;
        }

        // -----------------------------------------------------------------
        // load_layers (protocolo original)
        // -----------------------------------------------------------------

        private static async Task HandleLoadLayersAsync(Request req, Result result)
        {
            RequireProject();
            var map = await ResolveMapAsync(req.Map);
            result.Map = map.Name;
            Layer last = null;
            for (int i = 0; i < req.Paths.Count; i++)
            {
                var path = req.Paths[i];
                var name = i < req.LayerNames.Count ? req.LayerNames[i] : "";
                try
                {
                    var source = await PrepareSourceAsync(path);
                    var layer = await QueuedTask.Run(() =>
                        LayerFactory.Instance.CreateLayer(new Uri(source), map, -1, name ?? ""));
                    if (layer == null) throw new InvalidOperationException("ArcGIS Pro no pudo crear la capa");
                    last = layer;
                    result.Added.Add(new Added { Data = path, Layer = layer.Name });
                }
                catch (Exception ex)
                {
                    result.Errors.Add(new Failed { Data = path, Error = ex.Message });
                }
            }
            result.Ok = result.Errors.Count == 0;
            if (req.Zoom && last != null && MapView.Active != null && MapView.Active.Map == map)
            {
                try { await MapView.Active.ZoomToAsync(last); } catch { /* el zoom es opcional */ }
            }
        }

        // Mapa activo; si no hay, el pedido por nombre, el primero del proyecto, o uno nuevo que se abre.
        private static async Task<Map> ResolveMapAsync(string wanted)
        {
            if (string.IsNullOrWhiteSpace(wanted) && MapView.Active?.Map != null)
                return MapView.Active.Map;
            var map = await QueuedTask.Run(() =>
            {
                var items = Project.Current.GetItems<MapProjectItem>().ToList();
                var item = !string.IsNullOrWhiteSpace(wanted)
                    ? items.FirstOrDefault(i => string.Equals(i.Name, wanted, StringComparison.OrdinalIgnoreCase))
                    : items.FirstOrDefault();
                return item != null ? item.GetMap()
                    : MapFactory.Instance.CreateMap(string.IsNullOrWhiteSpace(wanted) ? "Atlas AI" : wanted, MapType.Map, MapViewingMode.Map);
            });
            if (MapView.Active?.Map != map)
                await FrameworkApplication.Panes.CreateMapPaneAsync(map);
            return map;
        }

        // LAS/LAZ se usan como LAS dataset (.lasd) dentro de la carpeta del proyecto.
        private static async Task<string> PrepareSourceAsync(string path)
        {
            if (!LasExts.Contains(Path.GetExtension(path).ToLowerInvariant())) return path;
            var folder = Path.Combine(Project.Current.HomeFolderPath, "lasd");
            Directory.CreateDirectory(folder);
            var lasd = Path.Combine(folder, Path.GetFileNameWithoutExtension(path) + ".lasd");
            if (!File.Exists(lasd))
            {
                var run = await Geoprocessing.ExecuteToolAsync("management.CreateLasDataset", Geoprocessing.MakeValueArray(path, lasd));
                if (run.IsFailed) throw new InvalidOperationException("CreateLasDataset fallo: " + string.Join("; ", run.Messages.Select(m => m.Text)));
            }
            return lasd;
        }

        // -----------------------------------------------------------------
        // zoom_to_layer: centra y ajusta la escala de la vista activa a la extension de una capa.
        // -----------------------------------------------------------------

        private static async Task HandleZoomToLayerAsync(Request req, Result result)
        {
            RequireProject();
            var map = await ResolveMapAsync(req.Map);
            result.Map = map.Name;
            var layer = await FindFeatureLayerAsync(map, req.Layer);
            result.Layer = layer.Name;
            if (MapView.Active == null || MapView.Active.Map != map)
                throw new InvalidOperationException("El mapa '" + map.Name + "' no tiene una vista activa para hacer zoom.");
            await MapView.Active.ZoomToAsync(layer);
            result.Ok = true;
            result.Message = "Zoom aplicado a " + layer.Name;
        }

        // -----------------------------------------------------------------
        // set_symbology: relleno solido, o valores unicos por campo (field + field_colors).
        // -----------------------------------------------------------------

        private static async Task HandleSetSymbologyAsync(Request req, Result result)
        {
            RequireProject();
            var map = await ResolveMapAsync(req.Map);
            result.Map = map.Name;
            var layer = await FindFeatureLayerAsync(map, req.Layer);
            result.Layer = layer.Name;
            await QueuedTask.Run(() =>
            {
                var geomType = layer.ShapeType;
                CIMRenderer renderer = !string.IsNullOrWhiteSpace(req.Field)
                    ? BuildUniqueValueRenderer(geomType, req.Field, req.FieldColors, req.OutlineColor, req.OutlineWidth)
                    : new CIMSimpleRenderer { Symbol = BuildFillSymbol(geomType, req.FillColor, req.OutlineColor, req.OutlineWidth).MakeSymbolReference() };
                layer.SetRenderer(renderer);
            });
            result.Ok = true;
            result.Message = "Simbologia aplicada a " + layer.Name;
        }

        private static async Task<FeatureLayer> FindFeatureLayerAsync(Map map, string name)
        {
            if (string.IsNullOrWhiteSpace(name))
                throw new InvalidOperationException("Falta el nombre de la capa (layer).");
            return await QueuedTask.Run(() =>
                map.GetLayersAsFlattenedList().OfType<FeatureLayer>()
                   .FirstOrDefault(l => string.Equals(l.Name, name, StringComparison.OrdinalIgnoreCase))
                ?? throw new InvalidOperationException($"No se encontro la capa '{name}' en el mapa '{map.Name}'."));
        }

        private static CIMColor ToColor(List<int> rgba, CIMColor fallback)
        {
            if (rgba == null || rgba.Count < 3) return fallback;
            var alphaPct = rgba.Count > 3 ? rgba[3] * 100.0 / 255.0 : 100.0;
            return ColorFactory.Instance.CreateRGBColor(rgba[0], rgba[1], rgba[2], alphaPct);
        }

        private static CIMSymbol BuildFillSymbol(esriGeometryType geomType, List<int> fillRgba, List<int> outlineRgba, double? outlineWidth)
        {
            var fill = ToColor(fillRgba, ColorFactory.Instance.GreyRGB);
            var outline = ToColor(outlineRgba, ColorFactory.Instance.BlackRGB);
            var width = outlineWidth.HasValue && outlineWidth.Value > 0 ? outlineWidth.Value : 1.0;
            switch (geomType)
            {
                case esriGeometryType.esriGeometryPoint:
                case esriGeometryType.esriGeometryMultipoint:
                    return SymbolFactory.Instance.ConstructPointSymbol(fill, 6);
                case esriGeometryType.esriGeometryPolyline:
                    return SymbolFactory.Instance.ConstructLineSymbol(fill, width);
                default:
                    return SymbolFactory.Instance.ConstructPolygonSymbol(
                        fill, SimpleFillStyle.Solid,
                        SymbolFactory.Instance.ConstructStroke(outline, width, SimpleLineStyle.Solid));
            }
        }

        private static CIMRenderer BuildUniqueValueRenderer(esriGeometryType geomType, string field,
            Dictionary<string, List<int>> fieldColors, List<int> outlineRgba, double? outlineWidth)
        {
            if (fieldColors == null || fieldColors.Count == 0)
                throw new InvalidOperationException("field_colors es obligatorio junto con field (mapa valor -> [r,g,b] por categoria).");
            var classes = fieldColors.Select(kv => new CIMUniqueValueClass
            {
                Values = new[] { new CIMUniqueValue { FieldValues = new[] { kv.Key } } },
                Label = kv.Key,
                Visible = true,
                Symbol = BuildFillSymbol(geomType, kv.Value, outlineRgba, outlineWidth).MakeSymbolReference(),
            }).ToArray();
            return new CIMUniqueValueRenderer
            {
                Fields = new[] { field },
                Groups = new[] { new CIMUniqueValueGroup { Classes = classes } },
            };
        }

        // -----------------------------------------------------------------
        // set_labels
        // -----------------------------------------------------------------

        private static async Task HandleSetLabelsAsync(Request req, Result result)
        {
            RequireProject();
            var map = await ResolveMapAsync(req.Map);
            result.Map = map.Name;
            var layer = await FindFeatureLayerAsync(map, req.Layer);
            result.Layer = layer.Name;
            await QueuedTask.Run(() =>
            {
                if (!string.IsNullOrWhiteSpace(req.LabelField))
                {
                    var def = layer.GetDefinition() as CIMFeatureLayer;
                    var labelClasses = def.LabelClasses?.ToList() ?? new List<CIMLabelClass>();
                    var lc = labelClasses.FirstOrDefault();
                    if (lc == null)
                    {
                        lc = new CIMLabelClass { Name = "Class 1", Visibility = true };
                        labelClasses.Insert(0, lc);
                    }
                    lc.Expression = "$feature." + req.LabelField;
                    lc.ExpressionEngine = LabelExpressionEngine.Arcade;
                    var color = ToColor(req.TextColor, ColorFactory.Instance.BlackRGB);
                    lc.TextSymbol = new CIMSymbolReference
                    {
                        Symbol = SymbolFactory.Instance.ConstructTextSymbol(color, req.FontSize > 0 ? req.FontSize : 10, "Arial", "Regular"),
                    };
                    def.LabelClasses = labelClasses.ToArray();
                    layer.SetDefinition(def);
                }
                layer.SetLabelVisibility(req.Enabled);
            });
            result.Ok = true;
            result.Message = (req.Enabled ? "Etiquetas activadas en " : "Etiquetas desactivadas en ") + layer.Name;
        }

        // -----------------------------------------------------------------
        // save_project
        // -----------------------------------------------------------------

        private static async Task HandleSaveProjectAsync(Request req, Result result)
        {
            RequireProject();
            if (Project.Current.ReadOnly)
                throw new InvalidOperationException("El proyecto actual es de solo lectura y no se puede guardar.");
            var saved = await RunOnUiThreadAsync(() => Project.Current.SaveAsync());
            if (!saved)
                throw new InvalidOperationException("ArcGIS Pro no pudo guardar el proyecto.");
            result.Ok = true;
            result.Message = "Proyecto guardado: " + Project.Current.Path;
        }

        // -----------------------------------------------------------------
        // create_layout: crea (o reutiliza) un layout con un marco de mapa y lo abre en vista de diseno.
        // -----------------------------------------------------------------

        private static async Task HandleCreateLayoutAsync(Request req, Result result)
        {
            RequireProject();
            var map = await ResolveMapAsync(req.Map);
            result.Map = map.Name;
            var name = string.IsNullOrWhiteSpace(req.LayoutName) ? "Layout Atlas AI" : req.LayoutName;
            var width = req.PageWidth > 0 ? req.PageWidth : 29.7;
            var height = req.PageHeight > 0 ? req.PageHeight : 21.0;
            var layout = await QueuedTask.Run(() =>
            {
                var existingItem = Project.Current.GetItems<LayoutProjectItem>()
                    .FirstOrDefault(i => string.Equals(i.Name, name, StringComparison.OrdinalIgnoreCase));
                MapFrame mapFrame;
                Layout lyt;
                if (existingItem != null)
                {
                    lyt = existingItem.GetLayout();
                    mapFrame = lyt.GetElementsAsFlattenedList().OfType<MapFrame>().FirstOrDefault(f => f.Map == map);
                }
                else
                {
                    lyt = LayoutFactory.Instance.CreateLayout(width, height, ParseUnit(req.PageUnits));
                    lyt.SetName(name);
                    var margin = 1.0;
                    var frameEnvelope = new EnvelopeBuilderEx(margin, margin, width - margin, height - margin, null).ToGeometry();
                    mapFrame = ElementFactory.Instance.CreateMapFrameElement(lyt, frameEnvelope, map, "Map Frame");
                }
                // Sin esto el marco queda con la extension completa (todo el mundo) en vez del area de
                // trabajo: se copia la camara de la vista activa, o si no hay vista, se encuadra a las capas.
                if (mapFrame != null)
                {
                    if (MapView.Active != null && MapView.Active.Map == map)
                        mapFrame.SetCamera(MapView.Active.Camera);
                    else
                        mapFrame.SetCamera(map.GetLayersAsFlattenedList().ToList(), false);
                }
                return lyt;
            });
            await RunOnUiThreadAsync(() => FrameworkApplication.Panes.CreateLayoutPaneAsync(layout));
            result.Layout = layout.Name;
            result.Ok = true;
            result.Message = "Layout '" + layout.Name + "' listo en vista de diseno.";
        }

        private static LinearUnit ParseUnit(string units)
        {
            if (string.Equals(units, "Inches", StringComparison.OrdinalIgnoreCase)) return LinearUnit.Inches;
            if (string.Equals(units, "Millimeters", StringComparison.OrdinalIgnoreCase)) return LinearUnit.Millimeters;
            if (string.Equals(units, "Points", StringComparison.OrdinalIgnoreCase)) return LinearUnit.Points;
            return LinearUnit.Centimeters;
        }

        // -----------------------------------------------------------------
        // add_map_surround: leyenda, norte, escala o tabla de atributos sobre un marco de mapa existente.
        // -----------------------------------------------------------------

        private static async Task HandleAddMapSurroundAsync(Request req, Result result)
        {
            RequireProject();
            var info = BuildSurroundInfo(req.SurroundType);

            // Project.GetItems/LayoutProjectItem.GetLayout/Layout.* exigen el hilo del MCT: si se llaman
            // fuera de QueuedTask.Run fallan con "must be called on the thread this object was created on.".
            string layerUri = null;
            if (info.MapSurroundType == MapSurroundType.Table)
            {
                if (string.IsNullOrWhiteSpace(req.Layer))
                    throw new InvalidOperationException("surround_type='table' requiere 'layer' (la capa cuya tabla se muestra).");
                var map = await ResolveMapAsync(req.Map);
                var layer = await FindFeatureLayerAsync(map, req.Layer);
                layerUri = layer.URI;
                result.Layer = layer.Name;
            }

            await QueuedTask.Run(() =>
            {
                var layoutItem = Project.Current.GetItems<LayoutProjectItem>()
                    .FirstOrDefault(i => string.Equals(i.Name, req.LayoutName, StringComparison.OrdinalIgnoreCase));
                if (layoutItem == null)
                    throw new InvalidOperationException($"No se encontro el layout '{req.LayoutName}'. Crealo antes con create_layout.");
                var layout = layoutItem.GetLayout();
                result.Layout = layout.Name;
                var mapFrame = layout.GetElementsAsFlattenedList().OfType<MapFrame>()
                    .FirstOrDefault(f => string.IsNullOrWhiteSpace(req.MapFrame) || string.Equals(f.Name, req.MapFrame, StringComparison.OrdinalIgnoreCase));
                if (mapFrame == null)
                    throw new InvalidOperationException("El layout no tiene un marco de mapa; crealo primero con create_layout.");
                info.MapFrameName = mapFrame.Name;
                if (layerUri != null) info.MapMemberUri = layerUri;
                var page = layout.GetPage();
                var (x, y, w, h) = DefaultSurroundBounds(info.MapSurroundType, req, page.Width, page.Height);
                var envelope = new EnvelopeBuilderEx(x, y, x + w, y + h, null).ToGeometry();
                ElementFactory.Instance.CreateMapSurroundElement(layout, envelope, info, DefaultSurroundName(info.MapSurroundType), true, null);
            });
            result.Ok = true;
            result.Message = req.SurroundType + " agregado al layout " + result.Layout;
        }

        private static MapSurroundInfo BuildSurroundInfo(string type) => (type ?? "").Trim().ToLowerInvariant() switch
        {
            "legend" or "leyenda" => new LegendInfo(),
            "north_arrow" or "northarrow" or "norte" => new NorthArrowInfo(),
            "scale_bar" or "scalebar" or "escala" => new ScaleBarInfo(),
            "table" or "tabla" => new TableFrameInfo(),
            _ => throw new InvalidOperationException("surround_type debe ser: legend, north_arrow, scale_bar o table."),
        };

        private static (double x, double y, double w, double h) DefaultSurroundBounds(MapSurroundType type, Request req, double pageW, double pageH)
        {
            if (req.X.HasValue && req.Y.HasValue && req.Width.HasValue && req.Height.HasValue)
                return (req.X.Value, req.Y.Value, req.Width.Value, req.Height.Value);
            switch (type)
            {
                case MapSurroundType.Legend: return (0.5, 0.5, Math.Min(8, Math.Max(pageW - 1, 2)), Math.Min(6, Math.Max(pageH - 1, 2)));
                case MapSurroundType.NorthArrow: return (Math.Max(pageW - 3, 0.5), Math.Max(pageH - 3, 0.5), 2, 2);
                case MapSurroundType.ScaleBar: return (Math.Max(pageW / 2 - 4, 0.5), 0.3, 8, 1.2);
                case MapSurroundType.Table: return (Math.Max(pageW / 2, 0.5), 0.5, Math.Min(pageW / 2 - 1, 10), Math.Min(pageH / 2, 6));
                default: return (1, 1, 6, 4);
            }
        }

        private static string DefaultSurroundName(MapSurroundType type) => type switch
        {
            MapSurroundType.Legend => "Leyenda",
            MapSurroundType.NorthArrow => "Norte",
            MapSurroundType.ScaleBar => "Escala",
            MapSurroundType.Table => "Tabla",
            _ => "Elemento",
        };

        // -----------------------------------------------------------------
        // add_layout_text: titulo, nota o mensaje de texto libre en el layout.
        // -----------------------------------------------------------------

        private static async Task HandleAddLayoutTextAsync(Request req, Result result)
        {
            RequireProject();
            if (string.IsNullOrWhiteSpace(req.Text))
                throw new InvalidOperationException("Falta 'text'.");
            await QueuedTask.Run(() =>
            {
                var layoutItem = Project.Current.GetItems<LayoutProjectItem>()
                    .FirstOrDefault(i => string.Equals(i.Name, req.LayoutName, StringComparison.OrdinalIgnoreCase));
                if (layoutItem == null)
                    throw new InvalidOperationException($"No se encontro el layout '{req.LayoutName}'. Crealo antes con create_layout.");
                var layout = layoutItem.GetLayout();
                result.Layout = layout.Name;
                var page = layout.GetPage();
                var x = req.X ?? page.Width / 2.0;
                var y = req.Y ?? page.Height - 1.5;
                var point = new MapPointBuilderEx(x, y, null).ToGeometry();
                var color = ToColor(req.TextColor, ColorFactory.Instance.BlackRGB);
                var symbol = SymbolFactory.Instance.ConstructTextSymbol(color, req.FontSize > 0 ? req.FontSize : 18, "Arial", "Bold");
                ElementFactory.Instance.CreateTextGraphicElement(layout, TextType.PointText, point, symbol, req.Text, "Texto Atlas AI");
            });
            result.Ok = true;
            result.Message = "Texto agregado al layout " + result.Layout;
        }

        // -----------------------------------------------------------------
        // add_map_grid: grilla de coordenadas (measured) o graticula (lat/lon) sobre un marco de mapa.
        // -----------------------------------------------------------------

        private static async Task HandleAddMapGridAsync(Request req, Result result)
        {
            RequireProject();
            if (!(req.GridSpacing.HasValue && req.GridSpacing.Value > 0))
                throw new InvalidOperationException("Falta 'grid_spacing' (intervalo > 0, en unidades del mapa o grados para graticula).");
            var isGraticule = string.Equals(req.GridType, "graticule", StringComparison.OrdinalIgnoreCase);

            await QueuedTask.Run(() =>
            {
                var layoutItem = Project.Current.GetItems<LayoutProjectItem>()
                    .FirstOrDefault(i => string.Equals(i.Name, req.LayoutName, StringComparison.OrdinalIgnoreCase));
                if (layoutItem == null)
                    throw new InvalidOperationException($"No se encontro el layout '{req.LayoutName}'. Crealo antes con create_layout.");
                var layout = layoutItem.GetLayout();
                result.Layout = layout.Name;
                var mapFrame = layout.GetElementsAsFlattenedList().OfType<MapFrame>()
                    .FirstOrDefault(f => string.IsNullOrWhiteSpace(req.MapFrame) || string.Equals(f.Name, req.MapFrame, StringComparison.OrdinalIgnoreCase));
                if (mapFrame == null)
                    throw new InvalidOperationException("El layout no tiene un marco de mapa; crealo primero con create_layout.");

                // El patron necesita el rango de coordenadas donde dibujar las lineas (Start/Stop), no
                // solo el intervalo: sin esto la grilla se crea pero no dibuja nada. Vertical (NorthSouth)
                // recorre X dentro de la extension visible del marco; horizontal (EastWest) recorre Y.
                var extent = mapFrame.GetViewExtent();
                var lineSymbol = SymbolFactory.Instance.ConstructLineSymbol(ColorFactory.Instance.GreyRGB, 0.3).MakeSymbolReference();
                CIMGridLine BuildLine(GridLineOrientation orientation, double start, double stop) => new CIMGridLine
                {
                    ElementType = GridElementType.Line,
                    GridLineOrientation = orientation,
                    Symbol = lineSymbol,
                    Pattern = new CIMGridPattern { Interval = req.GridSpacing.Value, Start = start, Stop = stop },
                };
                var gridLines = new[]
                {
                    BuildLine(GridLineOrientation.NorthSouth, extent.XMin, extent.XMax),
                    BuildLine(GridLineOrientation.EastWest, extent.YMin, extent.YMax),
                };
                CIMMapGrid grid = isGraticule
                    ? new CIMGraticule { GridLines = gridLines }
                    : new CIMMeasuredGrid { GridLines = gridLines };
                grid.Name = string.IsNullOrWhiteSpace(req.GridName) ? (isGraticule ? "Graticula" : "Grilla") : req.GridName;
                grid.IsVisible = true;

                var def = mapFrame.GetDefinition() as CIMMapFrame;
                var grids = def.Grids?.ToList() ?? new List<CIMMapGrid>();
                grids.Add(grid);
                def.Grids = grids.ToArray();
                mapFrame.SetDefinition(def);
            });
            result.Ok = true;
            result.Message = (isGraticule ? "Graticula" : "Grilla") + " agregada al layout " + result.Layout;
        }

        // -----------------------------------------------------------------
        // close_pro: cierra ArcGIS Pro. Escribe la respuesta ANTES de cerrar: despues de Close() no queda
        // tiempo para que el disco vea el archivo.
        // -----------------------------------------------------------------

        private async Task HandleCloseProAsync(Request req, Result result)
        {
            if (req.Save)
            {
                try
                {
                    if (Project.Current != null && !Project.Current.ReadOnly)
                        await RunOnUiThreadAsync(() => Project.Current.SaveAsync());
                }
                catch (Exception ex)
                {
                    result.Errors.Add(new Failed { Data = "", Error = "no se pudo guardar antes de cerrar: " + ex.Message });
                }
            }
            result.Ok = true;
            result.Message = "Cerrando ArcGIS Pro...";
            WriteResult(result);
            Log(result.Id + ": cerrando Pro por pedido de Atlas AI (save=" + req.Save + ")");
            await RunOnUiThreadAsync(() => FrameworkApplication.Close());
        }

        private void WriteResult(Result result)
        {
            try
            {
                var json = JsonSerializer.Serialize(result, new JsonSerializerOptions { WriteIndented = true });
                File.WriteAllText(Path.Combine(_dir, "results", result.Id + ".json"), json);
            }
            catch (Exception ex) { Log("resultado: " + ex.Message); }
        }
    }
}
