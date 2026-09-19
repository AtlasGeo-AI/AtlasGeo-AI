// Puente en vivo de Atlas AI para ArcGIS Pro.
//
// Atlas (proceso externo) deja peticiones JSON en <ATLAS_AI_HOME o ~/.atlasai>/arcgis/queue/<id>.json:
//   { "paths": ["C:\\datos\\capa.shp", ...], "map": null | "Nombre", "layer_names": [...], "zoom": true }
// Este modulo (autoLoad) las lee cada ~1.5 s, anade las capas al mapa ACTIVO (o crea/abre uno) y escribe
// results/<id>.json. Ademas mantiene heartbeat.json para que Atlas sepa que el puente esta vivo.
// No hace falta crear ni elegir un proyecto: se usa el que el usuario tenga abierto.

using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Threading;
using System.Threading.Tasks;
using ArcGIS.Core.CIM;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Core.Events;
using ArcGIS.Desktop.Core.Geoprocessing;
using ArcGIS.Desktop.Framework;
using ArcGIS.Desktop.Framework.Contracts;
using ArcGIS.Desktop.Framework.Threading.Tasks;
using ArcGIS.Desktop.Mapping;

namespace AtlasBridge
{
    internal class Request
    {
        [JsonPropertyName("paths")] public List<string> Paths { get; set; } = new List<string>();
        [JsonPropertyName("map")] public string Map { get; set; }
        [JsonPropertyName("layer_names")] public List<string> LayerNames { get; set; } = new List<string>();
        [JsonPropertyName("zoom")] public bool Zoom { get; set; } = true;
        // Sesion de Pro a la que va dirigida la peticion (si hay varias abiertas); null = cualquiera.
        [JsonPropertyName("pid")] public int? Pid { get; set; }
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
        [JsonPropertyName("map")] public string Map { get; set; }
        [JsonPropertyName("project")] public string Project { get; set; }
        [JsonPropertyName("added")] public List<Added> Added { get; set; } = new List<Added>();
        [JsonPropertyName("errors")] public List<Failed> Errors { get; set; } = new List<Failed>();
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
                    ["version"] = "1.2.0",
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

            try
            {
                if (Project.Current == null)
                    throw new InvalidOperationException("No hay ningun proyecto abierto en ArcGIS Pro: abre o crea uno (vacio sirve) y vuelve a intentarlo.");
                result.Project = Project.Current.Path;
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
                if (req.Zoom && last != null && MapView.Active != null && MapView.Active.Map == map)
                {
                    try { await MapView.Active.ZoomToAsync(last); } catch { /* el zoom es opcional */ }
                }
            }
            catch (Exception ex)
            {
                result.Errors.Add(new Failed { Data = "", Error = ex.Message });
            }
            WriteResult(result);
            Log(id + ": " + result.Added.Count + " capa(s), " + result.Errors.Count + " error(es)");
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
