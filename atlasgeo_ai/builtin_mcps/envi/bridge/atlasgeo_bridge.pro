; ==============================================================================
; SCRIPT_ID: atlasgeo_envi_bridge
; DESCRIPTION: Extension de ENVI "AtlasGeo Bridge": conecta la sesion de ENVI abierta con AtlasGeo AI (como el
;   add-in de ArcGIS Pro). Al arrancar ENVI anuncia en el buzon que esta escuchando (bridge.json + heartbeat) y
;   atiende con Timer.Set los pedidos que el gateway deja en box/ (dsp_*.txt mostrar, req_*.txt calculo): cada
;   linea es UNA sentencia IDL que se ejecuta con EXECUTE (ENVI corre en modo runtime: no puede compilar .pro).
;   Responde con lineas OUT/ERR/DONE en <pedido>.out. Ejecutado directamente (idlrt atlasgeo_bridge.sav) atiende
;   un solo pedido en modo headless (ATLASGEO_ENVI_REQUEST) y termina.
; INPUTS: {"box": "pedidos .txt del gateway", "env": "ATLASGEO_ENVI_BRIDGE_DIR, ATLASGEO_ENVI_OWNER, ATLASGEO_ENVI_REQUEST"}
; OUTPUTS: {"out": "lineas OUT/ERR/DONE por pedido"}
; DEPENDENCIES: [ENVI 5.x (IDL 8.3+: Timer.Set)]
; EPSG_TARGET: n/a
; ==============================================================================
; Se distribuye COMPILADO (dist/atlasgeo_bridge.sav, ver build.py): el ENVI normal (idlrt -novm envi_rt.sav) solo
; carga extensiones .sav. Solo se usan rutinas del sistema (sin librerias .pro como STRSPLIT o JSON_PARSE).
; BRIDGE_VERSION se repite en session/bridge.py: cambialas juntas.

function atlasgeo_bridge_version
  compile_opt idl2
  return, '2.1.0'
end

pro atlasgeo_bridge_beat
  compile_opt idl2
  common atlasgeo_bridge_c, dir, box, owner, started, paused, ticks, timer_id, ready
  openw, h, dir + '/heartbeat', /get_lun
  printf, h, string(systime(/seconds), format='(F0.1)')
  free_lun, h
end

pro atlasgeo_bridge_announce
  compile_opt idl2
  common atlasgeo_bridge_c, dir, box, owner, started, paused, ticks, timer_id, ready
  openw, j, dir + '/bridge.json.tmp', /get_lun
  printf, j, '{"bridge_version": "' + atlasgeo_bridge_version() + '", "owner": "' + owner + '", "started": ' + $
    string(systime(/seconds), format='(F0.1)') + '}'
  free_lun, j
  file_move, dir + '/bridge.json.tmp', dir + '/bridge.json', /overwrite
  atlasgeo_bridge_beat
end

; Ejecuta un pedido: cada linea con EXECUTE en ESTE ambito, donde existen `e` (ENVI), `u` (salida) y `tab`.
; Las variables propias empiezan por atg_ para no chocar con las del codigo del pedido.
pro atlasgeo_bridge_exec, atg_req, e
  compile_opt idl2
  atg_nm = file_basename(atg_req, '.txt')
  atg_box = file_dirname(atg_req)
  if file_test(atg_box + '/' + atg_nm + '.cancel') then begin   ; abandonado por el gateway antes de empezar
    file_delete, atg_req, atg_box + '/' + atg_nm + '.cancel', /allow_nonexistent, /quiet
    return
  endif
  atg_all = []
  atg_s = ''
  openr, atg_in, atg_req, /get_lun
  while ~eof(atg_in) do begin
    readf, atg_in, atg_s
    atg_all = [atg_all, atg_s]
  endwhile
  free_lun, atg_in
  file_delete, atg_req, /allow_nonexistent, /quiet
  atg_out = atg_box + '/' + atg_nm + '.out'
  tab = string(9b)
  openw, u, atg_out + '.tmp', /get_lun
  atg_unit = u
  atg_err = ''
  catch, atg_c
  if atg_c ne 0 then begin
    catch, /cancel
    atg_err = !error_state.msg
  endif else begin
    for atg_i = 0L, n_elements(atg_all) - 1 do begin
      if strtrim(atg_all[atg_i], 2) eq '' then continue
      if ~execute(atg_all[atg_i], 1, 1) then begin
        atg_err = !error_state.msg + ' (linea ' + strtrim(atg_i + 1, 2) + ')'
        break
      endif
    endfor
  endelse
  catch, /cancel
  if atg_err ne '' then printf, atg_unit, 'ERR' + tab + atg_err else printf, atg_unit, 'DONE'
  free_lun, atg_unit
  file_move, atg_out + '.tmp', atg_out, /overwrite
end

pro atlasgeo_bridge_tick, id, data
  compile_opt idl2
  common atlasgeo_bridge_c, dir, box, owner, started, paused, ticks, timer_id, ready
  catch, err
  if err ne 0 then begin
    catch, /cancel
    if ~paused then timer_id = Timer.Set(1.0, 'atlasgeo_bridge_tick')
    return
  endif
  if paused then return
  ; Recien arrancado ENVI la vista aun no existe: no se anuncia (ni se atienden pedidos) hasta que este lista.
  if ~ready then begin
    cur = ENVI(/CURRENT)
    if n_elements(cur) gt 0 then begin
      v = cur.GetView()
      if n_elements(v) gt 0 then begin
        if obj_valid(v) then begin
          ready = 1b
          atlasgeo_bridge_announce
        endif
      endif
    endif
    timer_id = Timer.Set(0.5, 'atlasgeo_bridge_tick')
    return
  endif
  ticks = ticks + 1L
  if (ticks mod 20L) eq 0L then atlasgeo_bridge_beat
  f = file_search(box + '/dsp_*.txt', count=n)
  if n eq 0 then f = file_search(box + '/req_*.txt', count=n)
  if n gt 0 then begin
    atlasgeo_bridge_exec, f[0], ENVI(/CURRENT)
    atlasgeo_bridge_beat
  endif
  timer_id = Timer.Set(0.25, 'atlasgeo_bridge_tick')
end

; Buzon publicado por AtlasGeo en su manifiesto de rutas (<perfil>/gateway/paths.json, lo escribe atlasgeo_ai.paths).
function atlasgeo_bridge_manifest_dir
  compile_opt idl2
  home = getenv('ATLASGEO_HOME')
  if home eq '' then home = getenv('USERPROFILE') + '/.atlasgeo'
  manifest = home + '/gateway/paths.json'
  if ~file_test(manifest, /read) then begin
    print, 'AtlasGeo Bridge: falta ' + manifest + ' (arranca AtlasGeo o ejecuta atlasgeo setup).'
    return, ''
  endif
  catch, err
  if err ne 0 then begin
    catch, /cancel
    print, 'AtlasGeo Bridge: manifiesto ilegible: ' + !error_state.msg
    return, ''
  endif
  lines = strarr(file_lines(manifest))
  openr, lun, manifest, /get_lun
  readf, lun, lines
  free_lun, lun
  text = strjoin(lines, ' ')
  ; ENVI runtime no tiene JSON_PARSE: se lee "bridges" > "envi" con rutinas del sistema (rutas con '/', sin escapes)
  key = '"envi": "'
  at = strpos(text, '"bridges"')
  if at ge 0 then at = strpos(text, key, at)
  if at lt 0 then begin
    print, 'AtlasGeo Bridge: el manifiesto no trae el buzon de ENVI: ' + manifest
    return, ''
  endif
  at = at + strlen(key)
  return, strmid(text, at, strpos(text, '"', at) - at)
end

pro atlasgeo_bridge_start
  compile_opt idl2
  common atlasgeo_bridge_c, dir, box, owner, started, paused, ticks, timer_id, ready
  if n_elements(started) gt 0 then if started then return
  dir = getenv('ATLASGEO_ENVI_BRIDGE_DIR')
  if dir eq '' then dir = atlasgeo_bridge_manifest_dir()
  if dir eq '' then return
  box = dir + '/box'
  file_mkdir, box
  old = file_search(box + '/*', count=n)
  if n gt 0 then file_delete, old, /allow_nonexistent, /quiet
  owner = getenv('ATLASGEO_ENVI_OWNER')
  if owner eq '' then owner = 'extension'
  paused = 0b
  ready = 0b
  ticks = 0L
  timer_id = Timer.Set(0.5, 'atlasgeo_bridge_tick')   ; se anuncia en el primer tick con la vista lista
  started = 1b
end

pro atlasgeo_bridge_extensions_init
  compile_opt idl2
  catch, err
  if err ne 0 then begin
    catch, /cancel
    print, 'AtlasGeo Bridge: no se pudo iniciar: ' + !error_state.msg
    return
  endif
  e = ENVI(/CURRENT)
  e.AddExtension, 'AtlasGeo Bridge (conectar/desconectar)', 'atlasgeo_bridge'
  atlasgeo_bridge_start
end

; Modo headless: `idlrt -novm atlasgeo_bridge.sav` con ATLASGEO_ENVI_REQUEST=<pedido.txt>; un pedido y salir.
pro atlasgeo_bridge_headless
  compile_opt idl2
  req = getenv('ATLASGEO_ENVI_REQUEST')
  catch, err
  if err ne 0 then begin
    catch, /cancel
    if req ne '' then begin
      openw, u, file_dirname(req) + '/' + file_basename(req, '.txt') + '.out', /get_lun
      printf, u, 'ERR' + string(9b) + !error_state.msg
      free_lun, u
    endif
    exit
  endif
  e = ENVI(/HEADLESS)
  atlasgeo_bridge_exec, req, e
  e.Close
  exit
end

; Accion del menu (conectar/desconectar). Sin argumentos = ejecutado como programa (modo headless).
; Va al final: IDL compila un archivo hasta la rutina que se llama como el.
pro atlasgeo_bridge, event
  compile_opt idl2
  common atlasgeo_bridge_c, dir, box, owner, started, paused, ticks, timer_id, ready
  if n_params() eq 0 then begin
    atlasgeo_bridge_headless
    return
  endif
  if n_elements(started) eq 0 then begin
    atlasgeo_bridge_start
    void = dialog_message('AtlasGeo Bridge: conectado', /information)
    return
  endif
  paused = ~paused
  if paused then begin
    if n_elements(timer_id) gt 0 then void = Timer.Cancel(timer_id)
    file_delete, dir + '/bridge.json', dir + '/heartbeat', /allow_nonexistent, /quiet
    msg = 'AtlasGeo Bridge: desconectado (AtlasGeo ya no usa esta ventana)'
  endif else begin
    atlasgeo_bridge_announce
    timer_id = Timer.Set(0.25, 'atlasgeo_bridge_tick')
    msg = 'AtlasGeo Bridge: conectado'
  endelse
  void = dialog_message(msg, /information)
end
