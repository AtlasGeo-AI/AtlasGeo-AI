// Puente en vivo de AtlasGeo AI para ArcGIS Pro.
//
// AtlasGeo (proceso externo) deja peticiones JSON en <bridges/arcgis del manifiesto gateway/paths.json>/queue/<id>.json:
//   { "action": "load_layers", "paths": [...], "map": null | "Nombre", "layer_names": [...], "zoom": true }
// "action" despacha entre: load_layers (por defecto, compat con el protocolo original), set_symbology,
// set_raster_symbology, set_labels, save_project, create_layout, close_pro y run_code (Python de AtlasGeo dentro de Pro: run_arcpy_code). Este modulo las lee cada ~1.5 s, las aplica sobre la
// sesion ACTIVA de Pro y escribe results/<id>.json. Cada peticion se reclama con un rename atomico a .processing,
// respeta expires_at (descarta lo caducado) y corre bajo un watchdog con CancellationToken. Ademas mantiene heartbeat.json para que AtlasGeo sepa que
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
using ArcGIS.Desktop.GeoProcessing;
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
        // Caducidad (unix, segundos): pasada esta hora AtlasGeo ya dejo de esperar la respuesta y la peticion se descarta
        // sin ejecutarse (evita que un close_pro/save/symbology olvidado se aplique horas despues).
        [JsonPropertyName("expires_at")] public double? ExpiresAt { get; set; }
        // Segundos que el watchdog espera a esta peticion (AtlasGeo manda su espera + margen); null = 90 s.
        [JsonPropertyName("timeout_s")] public double? TimeoutS { get; set; }
        // Lo fija el watchdog (no viene del JSON): los handlers lo consultan para abortar cuando vence el plazo.
        [JsonIgnore] public CancellationToken Cancel { get; set; }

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
        // Vectores: single | unique_values | graduated (null = unique_values si hay field, si no single).
        // Rasters: stretch | classify | unique_values | rgb.
        [JsonPropertyName("mode")] public string Mode { get; set; }

        // set_symbology / set_raster_symbology: rampa de color (nombre de un estilo del proyecto, o colores [r,g,b]
        // de inicio a fin) y clasificacion. method y stretch_type llegan con el nombre del enum del SDK.
        [JsonPropertyName("color_ramp")] public string ColorRamp { get; set; }
        [JsonPropertyName("colors")] public List<List<int>> Colors { get; set; }
        [JsonPropertyName("invert")] public bool Invert { get; set; }
        [JsonPropertyName("classes")] public int? Classes { get; set; }
        [JsonPropertyName("method")] public string Method { get; set; }
        [JsonPropertyName("breaks")] public List<double> Breaks { get; set; }

        // set_raster_symbology (bandas numeradas desde 1, como en el resto de AtlasGeo)
        [JsonPropertyName("bands")] public List<int> Bands { get; set; }
        [JsonPropertyName("stretch_type")] public string StretchType { get; set; }
        [JsonPropertyName("min_percent")] public double? MinPercent { get; set; }
        [JsonPropertyName("max_percent")] public double? MaxPercent { get; set; }
        [JsonPropertyName("std_devs")] public double? StdDevs { get; set; }
        [JsonPropertyName("value_colors")] public Dictionary<string, List<int>> ValueColors { get; set; }

        // set_labels
        [JsonPropertyName("enabled")] public bool Enabled { get; set; } = true;
        [JsonPropertyName("label_field")] public string LabelField { get; set; }
        [JsonPropertyName("font_size")] public double FontSize { get; set; } = 10;
        [JsonPropertyName("text_color")] public List<int> TextColor { get; set; }
        // Mascara (halo) del texto: contorno de color alrededor de las letras para que se lean sobre cualquier fondo.
        [JsonPropertyName("halo")] public bool Halo { get; set; } = true;
        [JsonPropertyName("halo_color")] public List<int> HaloColor { get; set; }
        [JsonPropertyName("halo_size")] public double HaloSize { get; set; } = 1.5;

        // create_layout / add_map_surround / add_layout_text
        [JsonPropertyName("layout_name")] public string LayoutName { get; set; }
        // null = A4 apaisado (29.7 x 21 cm) convertido a page_units.
        [JsonPropertyName("page_width")] public double? PageWidth { get; set; }
        [JsonPropertyName("page_height")] public double? PageHeight { get; set; }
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

        // save_project: destino .aprx para un proyecto SIN TITULO (sin esto Pro abriria el dialogo "Guardar como").
        [JsonPropertyName("project_path")] public string ProjectPath { get; set; }

        // run_code: caja AtlasGeoCode.pyt (junto al MCP) y la peticion JSON que su herramienta RunCode ejecuta.
        [JsonPropertyName("toolbox")] public string Toolbox { get; set; }
        [JsonPropertyName("request_file")] public string RequestFile { get; set; }

        // close_pro
        [JsonPropertyName("save")] public bool Save { get; set; } = false;
        [JsonPropertyName("discard_changes")] public bool DiscardChanges { get; set; } = false;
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
        // Version del puente: la del ensamblado (la fija <Version> del .csproj), no un literal aparte.
        private static readonly string BridgeVersion =
            typeof(Module1).Assembly.GetName().Version?.ToString(3) ?? "0.0.0";

        private static readonly string[] LasExts = { ".las", ".laz", ".zlas" };
        private Timer _timer;
        private Timer _beatTimer;
        private int _busy;
        private volatile string _projectPath;
        private long _started;
        private static string _dir;
        private static string _logFile;
        private static JsonElement? _layout;

        protected override bool Initialize()
        {
            try
            {
                _dir = LayoutPath("bridges", "arcgis");
                _logFile = Path.Combine(LayoutPath("logs"), "arcgis_bridge.log");
            }
            catch (Exception)
            {
                return false;   // sin el manifiesto de AtlasGeo (atlasgeo setup) el puente no sabe donde escuchar
            }
            Directory.CreateDirectory(Path.Combine(_dir, "queue"));
            Directory.CreateDirectory(Path.Combine(_dir, "heartbeats"));
            try { _started = new DateTimeOffset(System.Diagnostics.Process.GetCurrentProcess().StartTime).ToUnixTimeSeconds(); }
            catch { _started = DateTimeOffset.UtcNow.ToUnixTimeSeconds(); }
            Directory.CreateDirectory(Path.Combine(_dir, "results"));
            // El latido es INDEPENDIENTE del trabajo: si una peticion se cuelga (p. ej. Pro cambia de proyecto o muestra un
            // dialogo modal) AtlasGeo sigue viendo que el puente esta vivo. Solo lee estado cacheado, nunca la API de Pro.
            _projectPath = null;
            try { _projectPath = Project.Current?.Path; } catch { /* aun no hay proyecto */ }
            ProjectOpenedEvent.Subscribe(args =>
            {
                _projectPath = args?.Project?.Path;
                _ = AddAtlasToolboxAsync(false);    // caja AtlasGeo-AI del perfil en cada proyecto que se abre
            });
            ProjectClosedEvent.Subscribe(_ => { _projectPath = null; });
            if (_projectPath != null)
                _ = AddAtlasToolboxAsync(false);
            _beatTimer = new Timer(_ => Heartbeat(), null, 0, 1500);
            _timer = new Timer(_ => { var _t = TickAsync(); }, null, 2000, 1500);
            Log("puente iniciado en " + _dir);
            return true;
        }

        // Rutas que AtlasGeo publica ya resueltas (atlasgeo_ai.paths.publish_layout) en <perfil>/gateway/paths.json.
        private static string LayoutPath(params string[] keys)
        {
            if (_layout == null)
            {
                var manifest = Path.Combine(ResolveAtlasHome(), "gateway", "paths.json");
                using var doc = JsonDocument.Parse(File.ReadAllText(manifest));
                _layout = doc.RootElement.Clone();
            }
            var node = _layout.Value;
            foreach (var key in keys)
                node = node.GetProperty(key);
            return node.GetString();
        }

        // Raiz del perfil, solo para encontrar el manifiesto: ATLASGEO_HOME (con ~ y variables expandidos) o ~/.atlasgeo,
        // siempre como ruta ABSOLUTA (un valor relativo dependeria del directorio de trabajo de Pro).
        private static string ResolveAtlasHome()
        {
            var home = Environment.GetEnvironmentVariable("ATLASGEO_HOME");
            var profile = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            if (string.IsNullOrWhiteSpace(home))
                return Path.Combine(profile, ".atlasgeo");
            home = Environment.ExpandEnvironmentVariables(home.Trim());
            if (home == "~" || home.StartsWith("~/") || home.StartsWith("~\\"))
                home = Path.Combine(profile, home.Substring(1).TrimStart('/', '\\'));
            return Path.GetFullPath(home);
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
            try { File.AppendAllText(_logFile, DateTime.Now.ToString("s") + " " + text + Environment.NewLine); }
            catch { /* el log nunca debe romper Pro */ }
        }

        private int _tickCount;

        private async Task TickAsync()
        {
            if (Interlocked.Exchange(ref _busy, 1) == 1) return;
            try
            {
                if (Interlocked.Increment(ref _tickCount) % 40 == 1) PurgeStale();
                var files = Directory.GetFiles(Path.Combine(_dir, "queue"), "*.json").OrderBy(f => f, StringComparer.Ordinal).ToList();
                foreach (var file in files)
                {
                    var claimed = Claim(file);
                    if (claimed == null) continue;
                    await ProcessClaimedAsync(claimed);
                }
            }
            catch (Exception ex) { Log("tick: " + ex); }
            finally { Interlocked.Exchange(ref _busy, 0); }
        }

        // Reclama una peticion renombrandola a <id>.processing (atomico en el mismo volumen): de varias sesiones de Pro
        // solo una gana la carrera. Las dirigidas a otro pid se miran sin consumir y se dejan en la cola.
        private string Claim(string file)
        {
            try
            {
                var peek = JsonSerializer.Deserialize<Request>(File.ReadAllText(file));
                if (peek != null && peek.Pid.HasValue && peek.Pid.Value != Environment.ProcessId) return null;
            }
            catch (IOException) { return null; }
            catch (Exception) { /* ilegible: se reclama y se marca .bad en ProcessClaimedAsync */ }
            var claimed = Path.ChangeExtension(file, ".processing");
            try { File.Move(file, claimed); return claimed; }
            catch (IOException) { return null; }                    // otra sesion (u otro tick) la gano
            catch (UnauthorizedAccessException) { return null; }
        }

        private async Task ProcessClaimedAsync(string claimed)
        {
            var id = Path.GetFileNameWithoutExtension(claimed);
            var result = new Result { Id = id };
            Request req;
            try
            {
                req = JsonSerializer.Deserialize<Request>(File.ReadAllText(claimed))
                    ?? throw new InvalidDataException("la peticion esta vacia (null)");
                File.Delete(claimed);   // se consume antes de procesar: nunca se ejecuta dos veces
            }
            catch (Exception ex)
            {
                result.Errors.Add(new Failed { Data = claimed, Error = "peticion ilegible: " + ex.Message });
                try { File.Move(claimed, Path.ChangeExtension(claimed, ".bad"), true); } catch { /* nada */ }
                WriteResult(result);
                return;
            }

            if (req.ExpiresAt.HasValue && DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 1000.0 > req.ExpiresAt.Value)
            {
                Log(id + ": caducada, se descarta sin ejecutar");
                result.Errors.Add(new Failed { Data = "", Error = "peticion caducada: AtlasGeo ya habia dejado de esperarla, no se ejecuto." });
                WriteResult(result);
                return;
            }

            // Vigilante: una peticion colgada no debe bloquear el puente para siempre, pero tampoco se libera _busy
            // mientras la tarea siga viva (el siguiente tick lanzaria otra peticion en paralelo sobre la misma sesion).
            var seconds = req.TimeoutS.HasValue ? Math.Min(Math.Max(req.TimeoutS.Value, 10.0), 900.0) : 90.0;
            using var cts = new CancellationTokenSource();
            req.Cancel = cts.Token;
            var work = HandleAsync(req, result);
            if (await Task.WhenAny(work, Task.Delay(TimeSpan.FromSeconds(seconds))) != work)
            {
                cts.Cancel();
                Log("peticion sin respuesta en " + seconds + " s, se cancela: " + id);
                WriteResult(new Result
                {
                    Id = id,
                    Action = result.Action,
                    Errors = { new Failed { Data = "", Error = "ArcGIS Pro no respondio en " + seconds + " s (dialogo abierto o cambio de proyecto)." } },
                });
                try { await work; }   // espera a que termine de verdad antes de liberar _busy
                catch (Exception ex) { Log(id + " tras cancelar: " + ex.Message); }
            }
        }

        // Limpieza periodica: .bad y .processing huerfanos, peticiones caducadas o dirigidas a un Pro que ya no existe,
        // respuestas que nadie recogio y latidos de sesiones muertas.
        private void PurgeStale()
        {
            try
            {
                var now = DateTime.UtcNow;
                var nowUnix = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 1000.0;
                foreach (var f in Directory.GetFiles(Path.Combine(_dir, "queue")))
                {
                    var age = now - File.GetLastWriteTimeUtc(f);
                    var ext = Path.GetExtension(f).ToLowerInvariant();
                    var drop = (ext == ".bad" && age > TimeSpan.FromHours(1))
                        || ((ext == ".processing" || ext == ".tmp") && age > TimeSpan.FromMinutes(10));
                    if (!drop && ext == ".json")
                    {
                        try
                        {
                            var r = JsonSerializer.Deserialize<Request>(File.ReadAllText(f));
                            if (r != null && r.ExpiresAt.HasValue && nowUnix > r.ExpiresAt.Value) drop = true;
                            else if (r != null && r.Pid.HasValue && age > TimeSpan.FromSeconds(30) && !ProcessAlive(r.Pid.Value)) drop = true;
                        }
                        catch { /* ilegible o en escritura: se deja */ }
                    }
                    if (drop) { try { File.Delete(f); } catch { /* otra sesion ya la borro */ } }
                }
                foreach (var f in Directory.GetFiles(Path.Combine(_dir, "results"), "*.json"))
                    if (now - File.GetLastWriteTimeUtc(f) > TimeSpan.FromHours(1)) { try { File.Delete(f); } catch { } }
                foreach (var f in Directory.GetFiles(Path.Combine(_dir, "heartbeats"), "*.json"))
                    if (now - File.GetLastWriteTimeUtc(f) > TimeSpan.FromMinutes(10)) { try { File.Delete(f); } catch { } }
            }
            catch (Exception ex) { Log("purga: " + ex.Message); }
        }

        private static bool ProcessAlive(int pid)
        {
            try { System.Diagnostics.Process.GetProcessById(pid); return true; }
            catch (ArgumentException) { return false; }
            catch { return true; }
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
                    ["version"] = BridgeVersion,
                    ["bridge_version"] = BridgeVersion,
                    ["bridge_dir"] = _dir,
                };
                File.WriteAllText(HeartbeatFile(), JsonSerializer.Serialize(beat));
            }
            catch { /* el latido nunca debe romper Pro */ }
        }

        private async Task HandleAsync(Request req, Result result)
        {
            var id = result.Id;
            result.Action = string.IsNullOrWhiteSpace(req.Action) ? "load_layers" : req.Action;
            try
            {
                result.Project = Project.Current?.Path;
                switch (result.Action)
                {
                    case "load_layers": await HandleLoadLayersAsync(req, result); break;
                    case "zoom_to_layer": await HandleZoomToLayerAsync(req, result); break;
                    case "set_symbology": await HandleSetSymbologyAsync(req, result); break;
                    case "set_raster_symbology": await HandleSetRasterSymbologyAsync(req, result); break;
                    case "set_labels": await HandleSetLabelsAsync(req, result); break;
                    case "save_project": await HandleSaveProjectAsync(req, result); break;
                    case "create_layout": await HandleCreateLayoutAsync(req, result); break;
                    case "add_map_surround": await HandleAddMapSurroundAsync(req, result); break;
                    case "add_layout_text": await HandleAddLayoutTextAsync(req, result); break;
                    case "add_map_grid": await HandleAddMapGridAsync(req, result); break;
                    case "run_code": await HandleRunCodeAsync(req, result); break;
                    case "refresh_atlasgeo_toolbox": await HandleRefreshAtlasToolboxAsync(result); break;
                    case "close_pro": await HandleCloseProAsync(req, result); return;   // ya escribio y cierra Pro
                    default: throw new InvalidOperationException("Accion desconocida: " + result.Action);
                }
            }
            catch (OperationCanceledException) when (req.Cancel.IsCancellationRequested)
            {
                Log(id + " (" + result.Action + "): cancelada por el watchdog");
                return;
            }
            catch (Exception ex)
            {
                result.Errors.Add(new Failed { Data = "", Error = ex.Message });
            }
            if (req.Cancel.IsCancellationRequested) return;   // el watchdog ya escribio la respuesta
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
            var map = await ResolveMapAsync(req.Map, req.Cancel);
            result.Map = map.Name;
            Layer last = null;
            var newLayers = new List<Layer>();
            for (int i = 0; i < req.Paths.Count; i++)
            {
                req.Cancel.ThrowIfCancellationRequested();
                var path = req.Paths[i];
                var name = i < req.LayerNames.Count ? req.LayerNames[i] : "";
                try
                {
                    var source = await PrepareSourceAsync(path);
                    var layer = await QueuedTask.Run(() =>
                        LayerFactory.Instance.CreateLayer(new Uri(source), map, -1, name ?? ""));
                    if (layer == null) throw new InvalidOperationException("ArcGIS Pro no pudo crear la capa");
                    last = layer;
                    newLayers.Add(layer);
                    result.Added.Add(new Added { Data = path, Layer = layer.Name });
                }
                catch (Exception ex)
                {
                    result.Errors.Add(new Failed { Data = path, Error = ex.Message });
                }
            }
            await BringToTopAsync(map, newLayers);
            result.Ok = result.Errors.Count == 0;
            if (req.Zoom && last != null && MapView.Active != null && MapView.Active.Map == map)
            {
                try { await MapView.Active.ZoomToAsync(last); } catch { /* el zoom es opcional */ }
            }
        }

        // Las capas nuevas quedan ENCIMA de todo (mapa base incluido): puntos > lineas > poligonos > rasters, y dentro de cada
        // grupo en el orden en que se pidieron. Es cosmetico: si falla no se aborta la carga.
        private static async Task BringToTopAsync(Map map, List<Layer> layers)
        {
            if (layers.Count == 0) return;
            try
            {
                await QueuedTask.Run(() =>
                {
                    int Rank(Layer l)
                    {
                        if (l is FeatureLayer fl)
                        {
                            var t = fl.ShapeType;
                            if (t == esriGeometryType.esriGeometryPoint || t == esriGeometryType.esriGeometryMultipoint) return 0;
                            if (t == esriGeometryType.esriGeometryPolyline) return 1;
                            if (t == esriGeometryType.esriGeometryPolygon) return 2;
                            return 3;
                        }
                        return 4;
                    }
                    var ordered = layers.Select((l, i) => (layer: l, i)).OrderBy(t => Rank(t.layer)).ThenBy(t => t.i)
                        .Select(t => t.layer).ToList();
                    for (int k = ordered.Count - 1; k >= 0; k--) map.MoveLayer(ordered[k], 0);
                });
            }
            catch { /* el orden es opcional */ }
        }

        // Mapa activo; si no hay, el pedido por nombre, el primero del proyecto, o uno nuevo que se abre.
        private static async Task<Map> ResolveMapAsync(string wanted, CancellationToken ct = default)
        {
            ct.ThrowIfCancellationRequested();
            if (string.IsNullOrWhiteSpace(wanted) && MapView.Active?.Map != null)
                return MapView.Active.Map;
            var map = await QueuedTask.Run(() =>
            {
                var items = Project.Current.GetItems<MapProjectItem>().ToList();
                var item = !string.IsNullOrWhiteSpace(wanted)
                    ? items.FirstOrDefault(i => string.Equals(i.Name, wanted, StringComparison.OrdinalIgnoreCase))
                    : items.FirstOrDefault();
                return item != null ? item.GetMap()
                    : MapFactory.Instance.CreateMap(string.IsNullOrWhiteSpace(wanted) ? "AtlasGeo AI" : wanted, MapType.Map, MapViewingMode.Map);
            });
            ct.ThrowIfCancellationRequested();
            // CreateMapPaneAsync exige el hilo de UI de Pro; este codigo corre en el ThreadPool (Timer).
            if (MapView.Active?.Map != map)
                await RunOnUiThreadAsync(() => FrameworkApplication.Panes.CreateMapPaneAsync(map));
            return map;
        }

        private static readonly string[] FileExts = { ".shp", ".tif", ".tiff", ".img", ".jp2", ".lyrx", ".csv", ".las", ".laz", ".zlas" };

        // LAS/LAZ se usan como LAS dataset (.lasd). El .lasd vive en <perfil AtlasGeo>/arcgis/lasd/ (NO dentro de la carpeta
        // del proyecto del usuario: no se le ensucia) con un sufijo hash de la ruta para que dos nubes homonimas no choquen.
        private static async Task<string> PrepareSourceAsync(string path)
        {
            var ext = Path.GetExtension(path).ToLowerInvariant();
            // Archivos sueltos: falla claro aqui y no con el error generico de LayerFactory/CreateLasDataset.
            if (FileExts.Contains(ext) && !File.Exists(path))
                throw new FileNotFoundException("No existe el archivo: " + path);
            if (!LasExts.Contains(ext)) return path;
            var folder = Path.Combine(_dir, "lasd");
            Directory.CreateDirectory(folder);
            var key = Convert.ToHexString(System.Security.Cryptography.SHA1.HashData(
                System.Text.Encoding.UTF8.GetBytes(Path.GetFullPath(path).ToLowerInvariant()))).Substring(0, 8).ToLowerInvariant();
            var lasd = Path.Combine(folder, Path.GetFileNameWithoutExtension(path) + "_" + key + ".lasd");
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
            var map = await ResolveMapAsync(req.Map, req.Cancel);
            result.Map = map.Name;
            var layer = await FindLayerAsync(map, req.Layer);   // cualquier capa: vectorial, raster, LAS, mosaico...
            result.Layer = layer.Name;
            if (MapView.Active == null || MapView.Active.Map != map)
                throw new InvalidOperationException("El mapa '" + map.Name + "' no tiene una vista activa para hacer zoom.");
            await MapView.Active.ZoomToAsync(layer);
            result.Ok = true;
            result.Message = "Zoom aplicado a " + layer.Name;
        }

        // -----------------------------------------------------------------
        // set_symbology: simbolo unico, valores unicos por campo o colores graduados por clases de un campo numerico.
        // -----------------------------------------------------------------

        private static async Task HandleSetSymbologyAsync(Request req, Result result)
        {
            RequireProject();
            var map = await ResolveMapAsync(req.Map, req.Cancel);
            result.Map = map.Name;
            var layer = await FindFeatureLayerAsync(map, req.Layer);
            result.Layer = layer.Name;
            var field = string.IsNullOrWhiteSpace(req.Field) ? null : req.Field;
            var mode = string.IsNullOrWhiteSpace(req.Mode) ? (field != null ? "unique_values" : "single") : req.Mode;
            await QueuedTask.Run(() =>
            {
                var geomType = layer.ShapeType;
                var template = BuildFillSymbol(geomType, req.FillColor, req.OutlineColor, req.OutlineWidth).MakeSymbolReference();
                CIMRenderer renderer = mode switch
                {
                    "single" => new CIMSimpleRenderer { Symbol = template },
                    "unique_values" => BuildUniqueValueRenderer(layer, RequireField(layer, field, mode), template, req),
                    "graduated" => BuildGraduatedRenderer(layer, RequireField(layer, field, mode), template, req),
                    _ => throw new InvalidOperationException($"Modo de simbologia desconocido: '{mode}'."),
                };
                layer.SetRenderer(renderer);
            });
            result.Ok = true;
            result.Message = $"Simbologia ({mode}) aplicada a {layer.Name}";
        }

        private static string RequireField(FeatureLayer layer, string field, string mode) =>
            field != null ? ResolveFieldName(layer, field)
                          : throw new InvalidOperationException($"El modo '{mode}' necesita el campo (field) que lo clasifica.");

        // -----------------------------------------------------------------
        // set_raster_symbology: estiramiento, clasificacion, valores unicos o composicion RGB de una capa raster.
        // -----------------------------------------------------------------

        private static async Task HandleSetRasterSymbologyAsync(Request req, Result result)
        {
            RequireProject();
            var map = await ResolveMapAsync(req.Map, req.Cancel);
            result.Map = map.Name;
            var layer = await FindRasterLayerAsync(map, req.Layer);
            result.Layer = layer.Name;
            await QueuedTask.Run(() =>
            {
                var definition = BuildColorizerDefinition(layer, req, ResolveColorRamp(req));
                if (!layer.CanCreateColorizer(definition))
                    throw new InvalidOperationException(
                        $"La capa '{layer.Name}' no admite la simbologia '{req.Mode}' (revisa las bandas, el tipo de pixel o el campo).");
                var colorizer = layer.CreateColorizer(definition);
                ApplyRasterOverrides(colorizer, req);
                layer.SetColorizer(colorizer);
            });
            result.Ok = true;
            result.Message = $"Simbologia raster ({req.Mode}) aplicada a {layer.Name}";
        }

        // Definicion del colorizer segun el modo. Llamar dentro de QueuedTask.
        private static RasterColorizerDefinition BuildColorizerDefinition(BasicRasterLayer layer, Request req, CIMColorRamp ramp)
        {
            var bandCount = layer.GetRaster().GetBandCount();
            switch (req.Mode)
            {
                case "stretch":
                {
                    var definition = new StretchColorizerDefinition
                    {
                        BandIndex = BandIndex(req.Bands?.FirstOrDefault() ?? 1, bandCount),
                        ColorRamp = ramp,
                    };
                    if (!string.IsNullOrWhiteSpace(req.StretchType))
                        definition.StretchType = ParseOption<RasterStretchType>(req.StretchType, "stretch_type");
                    if (req.MinPercent.HasValue) definition.MinPercent = req.MinPercent;
                    if (req.MaxPercent.HasValue) definition.MaxPercent = req.MaxPercent;
                    if (req.StdDevs.HasValue) definition.StandardDeviationsParam = req.StdDevs;
                    return definition;
                }
                case "rgb":
                {
                    var bands = req.Bands is { Count: 3 } ? req.Bands : new List<int> { 1, 2, 3 };
                    var definition = new RGBColorizerDefinition
                    {
                        RedBandIndex = BandIndex(bands[0], bandCount),
                        GreenBandIndex = BandIndex(bands[1], bandCount),
                        BlueBandIndex = BandIndex(bands[2], bandCount),
                    };
                    if (!string.IsNullOrWhiteSpace(req.StretchType))
                        definition.StretchType = ParseOption<RasterStretchType>(req.StretchType, "stretch_type");
                    if (req.MinPercent.HasValue) definition.MinPercent = req.MinPercent;
                    if (req.MaxPercent.HasValue) definition.MaxPercent = req.MaxPercent;
                    if (req.StdDevs.HasValue) definition.StandardDeviationsParam = req.StdDevs;
                    return definition;
                }
                case "classify":
                    return new ClassifyColorizerDefinition
                    {
                        FieldName = RasterField(req),
                        NumberOfClasses = req.Breaks?.Count ?? req.Classes ?? DefaultClasses,
                        ClassificationType = ParseOption<ClassificationMethod>(req.Method ?? DefaultMethod, "method"),
                        ColorRamp = ramp,
                    };
                case "unique_values":
                    return new UniqueValueColorizerDefinition { FieldName = RasterField(req), ColorRamp = ramp };
                default:
                    throw new InvalidOperationException($"Modo de simbologia raster desconocido: '{req.Mode}'.");
            }
        }

        // Cortes manuales (classify) y colores fijos por valor (unique_values) sobre el colorizer que genero Pro.
        private static void ApplyRasterOverrides(CIMRasterColorizer colorizer, Request req)
        {
            if (colorizer is CIMRasterClassifyColorizer classify && req.Breaks is { Count: > 0 })
            {
                var labels = BreakLabels(classify.MinimumBreak, req.Breaks);
                for (var i = 0; i < classify.ClassBreaks.Length && i < req.Breaks.Count; i++)
                {
                    classify.ClassBreaks[i].UpperBound = req.Breaks[i];
                    classify.ClassBreaks[i].Label = labels[i];
                }
                classify.ClassificationMethod = ClassificationMethod.Manual;
            }
            if (colorizer is CIMRasterUniqueValueColorizer unique && req.ValueColors is { Count: > 0 })
            {
                foreach (var cls in unique.Groups?.SelectMany(g => g.Classes ?? Array.Empty<CIMRasterUniqueValueClass>())
                                    ?? Enumerable.Empty<CIMRasterUniqueValueClass>())
                {
                    var key = cls.Values?.FirstOrDefault(v => req.ValueColors.ContainsKey(v));
                    if (key != null) cls.Color = ToColor(req.ValueColors[key], cls.Color);
                }
            }
        }

        private const int DefaultClasses = 5;
        private const string DefaultMethod = "NaturalBreaks";
        private const string DefaultRasterField = "Value";

        private static string RasterField(Request req) => string.IsNullOrWhiteSpace(req.Field) ? DefaultRasterField : req.Field;

        // Banda numerada desde 1 (como la escribe el usuario) al indice desde 0 del SDK, validada contra el raster.
        private static int BandIndex(int band, int bandCount) =>
            band >= 1 && band <= bandCount ? band - 1
                : throw new InvalidOperationException($"La banda {band} no existe: el raster tiene {bandCount} banda(s).");

        private static T ParseOption<T>(string value, string option) where T : struct, Enum =>
            Enum.TryParse<T>(value, true, out var parsed) ? parsed
                : throw new InvalidOperationException($"Valor de {option} desconocido: '{value}'.");

        // Etiquetas "desde - hasta" de cortes manuales; el primer tramo parte del minimo de los datos.
        private static string[] BreakLabels(double minimum, IList<double> breaks)
        {
            var labels = new string[breaks.Count];
            var lower = minimum;
            for (var i = 0; i < breaks.Count; i++)
            {
                labels[i] = $"{lower:G6} - {breaks[i]:G6}";
                lower = breaks[i];
            }
            return labels;
        }

        // Rampa pedida: colores [r,g,b] de inicio a fin, o el nombre de una rampa de los estilos del proyecto
        // (ArcGIS Colors y demas). null = la de Pro por defecto. Llamar dentro de QueuedTask.
        private static CIMColorRamp ResolveColorRamp(Request req)
        {
            CIMColorRamp ramp = null;
            if (req.Colors is { Count: >= 2 })
                ramp = BuildColorRamp(req.Colors);
            else if (!string.IsNullOrWhiteSpace(req.ColorRamp))
                ramp = FindStyleColorRamp(req.ColorRamp);
            return ramp != null && req.Invert ? ColorFactory.Instance.ReverseColorRamp(ramp) : ramp;
        }

        private static CIMColorRamp BuildColorRamp(List<List<int>> colors)
        {
            var parts = colors.Zip(colors.Skip(1), (from, to) => ColorFactory.Instance.ConstructColorRamp(
                ColorRampAlgorithm.LinearContinuous, ToColor(from, ColorFactory.Instance.BlackRGB),
                ToColor(to, ColorFactory.Instance.BlackRGB))).ToArray();
            if (parts.Length == 1) return parts[0];
            return new CIMMultipartColorRamp
            {
                ColorRamps = parts,
                Weights = Enumerable.Repeat(1.0 / parts.Length, parts.Length).ToArray(),
            };
        }

        private static CIMColorRamp FindStyleColorRamp(string name)
        {
            var found = Project.Current.GetItems<StyleProjectItem>()
                .SelectMany(style => style.SearchColorRamps(name))
                .ToList();
            var hit = found.FirstOrDefault(r => string.Equals(r.Name, name, StringComparison.OrdinalIgnoreCase))
                      ?? (found.Count == 1 ? found[0] : null);
            if (hit != null) return hit.ColorRamp;
            throw new InvalidOperationException(found.Count == 0
                ? $"No hay ninguna rampa de color '{name}' en los estilos del proyecto (ArcGIS Colors y demas)."
                : $"La rampa '{name}' no es exacta; parecidas: {string.Join(", ", found.Select(r => r.Name).Distinct().Take(15))}.");
        }

        // Cualquier capa del mapa por nombre (sin distinguir mayusculas).
        private static async Task<Layer> FindLayerAsync(Map map, string name)
        {
            if (string.IsNullOrWhiteSpace(name))
                throw new InvalidOperationException("Falta el nombre de la capa (layer).");
            return await QueuedTask.Run(() =>
                map.GetLayersAsFlattenedList()
                   .FirstOrDefault(l => string.Equals(l.Name, name, StringComparison.OrdinalIgnoreCase))
                ?? throw new InvalidOperationException($"No se encontro la capa '{name}' en el mapa '{map.Name}'."));
        }

        // Capa vectorial por nombre; si existe pero es raster/LAS/mosaico lo dice en vez de "no se encontro".
        private static async Task<FeatureLayer> FindFeatureLayerAsync(Map map, string name)
        {
            var layer = await FindLayerAsync(map, name);
            if (layer is FeatureLayer fl) return fl;
            throw new InvalidOperationException(
                $"La capa '{layer.Name}' es de tipo {layer.GetType().Name}, no vectorial: la simbologia por campo, las etiquetas y las tablas "
                + "solo aplican a capas de entidades. Para un raster usa set_raster_symbology; zoom_to_layer funciona con rasters/LAS.");
        }

        private static async Task<BasicRasterLayer> FindRasterLayerAsync(Map map, string name)
        {
            var layer = await FindLayerAsync(map, name);
            if (layer is BasicRasterLayer raster) return raster;
            throw new InvalidOperationException(
                $"La capa '{layer.Name}' es de tipo {layer.GetType().Name}, no raster: para capas vectoriales usa set_layer_symbology.");
        }

        // Nombre real del campo (sin distinguir mayusculas) validado contra los campos de la capa. Llamar dentro de QueuedTask.
        private static string ResolveFieldName(FeatureLayer layer, string wanted)
        {
            var names = layer.GetFieldDescriptions().Select(f => f.Name).ToList();
            var hit = names.FirstOrDefault(n => string.Equals(n, wanted, StringComparison.OrdinalIgnoreCase));
            if (hit == null)
                throw new InvalidOperationException(
                    $"La capa '{layer.Name}' no tiene el campo '{wanted}'. Campos: {string.Join(", ", names.Take(60))}.");
            return hit;
        }

        // Campo seguro dentro de una expresion Arcade: $feature["campo"] (admite espacios, acentos y palabras reservadas).
        private static string ArcadeField(string field) =>
            "$feature[\"" + field.Replace("\\", "\\\\").Replace("\"", "\\\"") + "\"]";

        // Mascara (halo) del texto: relleno solido alrededor de las letras (blanco por defecto).
        private static CIMTextSymbol ApplyHalo(CIMTextSymbol symbol, Request req)
        {
            if (!req.Halo || req.HaloSize <= 0) return symbol;
            var haloColor = ToColor(req.HaloColor, ColorFactory.Instance.WhiteRGB);
            symbol.HaloSize = req.HaloSize;
            symbol.HaloSymbol = SymbolFactory.Instance.ConstructPolygonSymbol(haloColor, SimpleFillStyle.Solid, null);
            return symbol;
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
                {
                    var point = SymbolFactory.Instance.ConstructPointSymbol(fill, 6, SimpleMarkerStyle.Circle);
                    // El contorno del marcador solo se toca si el llamador lo pidio (outline_color/outline_width).
                    if ((outlineRgba != null || outlineWidth.HasValue)
                        && point.SymbolLayers.FirstOrDefault() is CIMVectorMarker marker
                        && marker.MarkerGraphics?.FirstOrDefault()?.Symbol is CIMPolygonSymbol markerPoly)
                    {
                        var layers = markerPoly.SymbolLayers.ToList();
                        var stroke = layers.OfType<CIMSolidStroke>().FirstOrDefault();
                        if (stroke != null) { stroke.Color = outline; stroke.Width = width; }
                        else layers.Insert(0, SymbolFactory.Instance.ConstructStroke(outline, width, SimpleLineStyle.Solid));
                        markerPoly.SymbolLayers = layers.ToArray();
                    }
                    return point;
                }
                case esriGeometryType.esriGeometryPolyline:
                    return SymbolFactory.Instance.ConstructLineSymbol(fill, width);
                default:
                    return SymbolFactory.Instance.ConstructPolygonSymbol(
                        fill, SimpleFillStyle.Solid,
                        SymbolFactory.Instance.ConstructStroke(outline, width, SimpleLineStyle.Solid));
            }
        }

        // Una clase por cada valor del campo con colores de la rampa; field_colors fija el color de valores concretos.
        // Llamar dentro de QueuedTask.
        private static CIMRenderer BuildUniqueValueRenderer(FeatureLayer layer, string field, CIMSymbolReference template, Request req)
        {
            var definition = new UniqueValueRendererDefinition
            {
                ValueFields = new List<string> { field },
                SymbolTemplate = template,
                ColorRamp = ResolveColorRamp(req),
                UseDefaultSymbol = true,
                DefaultSymbol = template,
            };
            var renderer = (CIMUniqueValueRenderer)layer.CreateRenderer(definition);
            if (req.FieldColors is { Count: > 0 })
            {
                var geomType = layer.ShapeType;
                foreach (var cls in renderer.Groups?.SelectMany(g => g.Classes ?? Array.Empty<CIMUniqueValueClass>())
                                    ?? Enumerable.Empty<CIMUniqueValueClass>())
                {
                    var key = cls.Values?.SelectMany(v => v.FieldValues ?? Array.Empty<string>())
                                         .FirstOrDefault(v => req.FieldColors.ContainsKey(v));
                    if (key != null)
                        cls.Symbol = BuildFillSymbol(geomType, req.FieldColors[key], req.OutlineColor, req.OutlineWidth).MakeSymbolReference();
                }
            }
            return renderer;
        }

        // Colores graduados: clases de un campo numerico por metodo (o cortes manuales) coloreadas con la rampa.
        // Llamar dentro de QueuedTask.
        private static CIMRenderer BuildGraduatedRenderer(FeatureLayer layer, string field, CIMSymbolReference template, Request req)
        {
            var definition = new GraduatedColorsRendererDefinition
            {
                ClassificationField = field,
                ClassificationMethod = ParseOption<ClassificationMethod>(req.Method ?? DefaultMethod, "method"),
                BreakCount = req.Breaks?.Count ?? req.Classes ?? DefaultClasses,
                SymbolTemplate = template,
                ColorRamp = ResolveColorRamp(req),
            };
            var renderer = (CIMClassBreaksRenderer)layer.CreateRenderer(definition);
            if (req.Breaks is { Count: > 0 })
            {
                var labels = BreakLabels(renderer.MinimumBreak, req.Breaks);
                for (var i = 0; i < renderer.Breaks.Length && i < req.Breaks.Count; i++)
                {
                    renderer.Breaks[i].UpperBound = req.Breaks[i];
                    renderer.Breaks[i].Label = labels[i];
                }
                renderer.ClassificationMethod = ClassificationMethod.Manual;
            }
            return renderer;
        }

        // -----------------------------------------------------------------
        // set_labels
        // -----------------------------------------------------------------

        private static async Task HandleSetLabelsAsync(Request req, Result result)
        {
            RequireProject();
            var map = await ResolveMapAsync(req.Map, req.Cancel);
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
                    lc.Expression = ArcadeField(ResolveFieldName(layer, req.LabelField));
                    lc.ExpressionEngine = LabelExpressionEngine.Arcade;
                    var color = ToColor(req.TextColor, ColorFactory.Instance.BlackRGB);
                    lc.TextSymbol = new CIMSymbolReference
                    {
                        Symbol = ApplyHalo(SymbolFactory.Instance.ConstructTextSymbol(color, req.FontSize > 0 ? req.FontSize : 10, "Arial", "Regular"), req),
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
            // Proyecto sin titulo (Pro lo crea en %TEMP%\ArcGISProTempNNN\Untitled\Untitled.aprx): SaveAsync() abriria el
            // dialogo "Guardar como" y el puente quedaria bloqueado. Se guarda directo en project_path con SaveAsAsync.
            var current = Project.Current.Path ?? "";
            var untitled = current.IndexOf("ArcGISProTemp", StringComparison.OrdinalIgnoreCase) >= 0;
            bool saved;
            if (untitled)
            {
                if (string.IsNullOrWhiteSpace(req.ProjectPath))
                    throw new InvalidOperationException(
                        "El proyecto no tiene titulo y guardarlo abriria un dialogo en Pro: indica project_path (ruta .aprx).");
                var target = Path.GetFullPath(req.ProjectPath);
                if (!string.Equals(Path.GetExtension(target), ".aprx", StringComparison.OrdinalIgnoreCase))
                    throw new InvalidOperationException("project_path debe terminar en .aprx: " + target);
                // SaveAsAsync(ruta) trata la ruta como la CARPETA del proyecto y nombra el .aprx por su nombre base: con
                // "X.aprx" quedaba "X.aprx/X.aprx" (carpeta con extension). Se pasa la ruta SIN extension.
                var projectFolder = Path.Combine(Path.GetDirectoryName(target), Path.GetFileNameWithoutExtension(target));
                Directory.CreateDirectory(Path.GetDirectoryName(projectFolder));
                saved = await RunOnUiThreadAsync(() => Project.Current.SaveAsAsync(projectFolder));
            }
            else
            {
                saved = await RunOnUiThreadAsync(() => Project.Current.SaveAsync());
            }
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
            var map = await ResolveMapAsync(req.Map, req.Cancel);
            result.Map = map.Name;
            var name = string.IsNullOrWhiteSpace(req.LayoutName) ? "Layout AtlasGeo AI" : req.LayoutName;
            var perCm = UnitsPerCentimeter(req.PageUnits);
            var width = req.PageWidth.HasValue && req.PageWidth.Value > 0 ? req.PageWidth.Value : 29.7 * perCm;
            var height = req.PageHeight.HasValue && req.PageHeight.Value > 0 ? req.PageHeight.Value : 21.0 * perCm;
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
                    var margin = 1.0 * perCm;   // 1 cm expresado en la unidad de pagina pedida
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

        // Cuantas unidades de pagina caben en 1 cm (Centimeters=1, Millimeters=10, Inches=1/2.54, Points=72/2.54).
        private static double UnitsPerCentimeter(string units)
        {
            if (string.Equals(units, "Inches", StringComparison.OrdinalIgnoreCase)) return 1.0 / 2.54;
            if (string.Equals(units, "Millimeters", StringComparison.OrdinalIgnoreCase)) return 10.0;
            if (string.Equals(units, "Points", StringComparison.OrdinalIgnoreCase)) return 72.0 / 2.54;
            return 1.0;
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
                var map = await ResolveMapAsync(req.Map, req.Cancel);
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
            // Fracciones de la pagina: valen para cualquier unidad (cm, pulgadas, puntos...).
            switch (type)
            {
                case MapSurroundType.Legend: return (0.02 * pageW, 0.03 * pageH, 0.27 * pageW, 0.30 * pageH);
                case MapSurroundType.NorthArrow: return (0.90 * pageW, 0.86 * pageH, 0.07 * pageW, 0.10 * pageH);
                case MapSurroundType.ScaleBar: return (0.35 * pageW, 0.015 * pageH, 0.27 * pageW, 0.06 * pageH);
                case MapSurroundType.Table: return (0.50 * pageW, 0.03 * pageH, 0.45 * pageW, 0.30 * pageH);
                default: return (0.03 * pageW, 0.05 * pageH, 0.20 * pageW, 0.20 * pageH);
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
                var y = req.Y ?? page.Height * 0.93;
                var point = new MapPointBuilderEx(x, y, null).ToGeometry();
                var color = ToColor(req.TextColor, ColorFactory.Instance.BlackRGB);
                var symbol = ApplyHalo(SymbolFactory.Instance.ConstructTextSymbol(color, req.FontSize > 0 ? req.FontSize : 18, "Arial", "Bold"), req);
                ElementFactory.Instance.CreateTextGraphicElement(layout, TextType.PointText, point, symbol, req.Text, "Texto AtlasGeo AI");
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
        // run_code: ejecuta la herramienta RunCode de AtlasGeoCode.pyt como geoproceso DENTRO de Pro, asi el codigo
        // ve el proyecto abierto (arcpy.mp.ArcGISProject("CURRENT")). El resultado del codigo lo escribe la propia
        // herramienta en el archivo que indica la peticion; aqui solo se informa si la herramienta corrio.
        // -----------------------------------------------------------------

        private const string CodeToolboxName = "AtlasGeoCode.pyt";

        private static async Task HandleRunCodeAsync(Request req, Result result)
        {
            RequireProject();
            if (string.IsNullOrWhiteSpace(req.Toolbox) || !string.Equals(Path.GetFileName(req.Toolbox), CodeToolboxName,
                    StringComparison.OrdinalIgnoreCase) || !File.Exists(req.Toolbox))
                throw new InvalidOperationException("run_code solo ejecuta la caja " + CodeToolboxName + " de AtlasGeo.");
            if (string.IsNullOrWhiteSpace(req.RequestFile) || !File.Exists(req.RequestFile))
                throw new FileNotFoundException("No existe la peticion de codigo: " + req.RequestFile);
            req.Cancel.ThrowIfCancellationRequested();
            var run = await Geoprocessing.ExecuteToolAsync(Path.Combine(req.Toolbox, "RunCode"),
                Geoprocessing.MakeValueArray(req.RequestFile), null, null, null, GPExecuteToolFlags.None);
            var messages = string.Join("; ", run.Messages.Select(m => m.Text).Where(t => !string.IsNullOrWhiteSpace(t)));
            if (run.IsFailed)
                throw new InvalidOperationException("El codigo fallo en ArcGIS Pro: " + messages);
            result.Ok = true;
            result.Message = messages;
        }

        // -----------------------------------------------------------------
        // Caja AtlasGeo-AI: AtlasGeo la deja en <perfil>/tools/arcgispro/ con las tools que guarda. Se anade a cada
        // proyecto que se abre (Catalogo > Cajas de herramientas) y, tras guardar una tool, se quita y se vuelve a
        // anadir para que Pro relea sus herramientas. Sin la caja (aun no hay tools) no se hace nada.
        // -----------------------------------------------------------------

        private const string AtlasToolboxName = "AtlasGeo-AI.pyt";

        private static string AtlasToolboxPath() =>
            Path.Combine(LayoutPath("tools", "arcgispro"), AtlasToolboxName);

        private async Task<bool> AddAtlasToolboxAsync(bool reload)
        {
            var path = AtlasToolboxPath();
            if (!File.Exists(path))
                return false;
            try
            {
                return await QueuedTask.Run(() =>
                {
                    var project = Project.Current;
                    if (project == null)
                        return false;
                    var existing = project.GetItems<GeoprocessingProjectItem>().FirstOrDefault(i =>
                        string.Equals(Path.GetFullPath(i.Path), path, StringComparison.OrdinalIgnoreCase));
                    if (existing != null && !reload)
                        return false;
                    if (existing != null)
                        project.RemoveItem(existing);
                    return ItemFactory.Instance.Create(path) is IProjectItem item && project.AddItem(item);
                });
            }
            catch (Exception ex)
            {
                Log("no se pudo anadir la caja AtlasGeo-AI: " + ex.Message);
                return false;
            }
        }

        private async Task HandleRefreshAtlasToolboxAsync(Result result)
        {
            RequireProject();
            if (!File.Exists(AtlasToolboxPath()))
                throw new FileNotFoundException("Aun no hay caja AtlasGeo-AI: " + AtlasToolboxPath());
            result.Ok = await AddAtlasToolboxAsync(true);
            result.Message = result.Ok ? "Caja AtlasGeo-AI recargada en el proyecto." : "No se pudo recargar la caja AtlasGeo-AI.";
        }

        // -----------------------------------------------------------------
        // close_pro: cierra ArcGIS Pro. Escribe la respuesta ANTES de cerrar: despues de Close() no queda
        // tiempo para que el disco vea el archivo.
        // -----------------------------------------------------------------

        private async Task HandleCloseProAsync(Request req, Result result)
        {
            // Con cambios sin guardar, FrameworkApplication.Close() abre un dialogo modal y la sesion queda colgada:
            // sin save ni discard_changes explicito se informa y no se cierra.
            var dirty = false;
            try { dirty = Project.Current != null && Project.Current.IsDirty; } catch { /* propiedad no disponible */ }
            if (!req.Save && dirty && !req.DiscardChanges)
            {
                result.Ok = false;
                result.Errors.Add(new Failed
                {
                    Data = "",
                    Error = "El proyecto tiene cambios sin guardar: cerrar Pro mostraria un dialogo y quedaria bloqueado. "
                          + "Repite con save=true, o con discard_changes=true para descartarlos explicitamente.",
                });
                WriteResult(result);
                return;
            }
            if (!req.Save && dirty && req.DiscardChanges)
            {
                try { Project.Current.SetDirty(false); }   // marca el proyecto como limpio: Close() no preguntara
                catch (Exception ex) { Log("no se pudo marcar el proyecto como limpio: " + ex.Message); }
            }
            if (req.Save)
            {
                try
                {
                    if (Project.Current != null && !Project.Current.ReadOnly)
                    {
                        var saved = await RunOnUiThreadAsync(() => Project.Current.SaveAsync());
                        if (!saved) throw new InvalidOperationException("ArcGIS Pro no pudo guardar el proyecto");
                    }
                }
                catch (Exception ex)
                {
                    // Pidieron guardar y no se pudo: NO se cierra (cerrar ahora perderia los cambios).
                    result.Ok = false;
                    result.Errors.Add(new Failed { Data = "", Error = "no se pudo guardar antes de cerrar, Pro sigue abierto: " + ex.Message });
                    WriteResult(result);
                    return;
                }
            }
            result.Ok = true;
            result.Message = "Cerrando ArcGIS Pro...";
            WriteResult(result);
            Log(result.Id + ": cerrando Pro por pedido de AtlasGeo AI (save=" + req.Save + ")");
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
