#!/usr/bin/env python3
"""Validador de lectura AGIS (contrato 1.1.2). Clasifica el esquema y valida valores sin exigir campos internos ni inferir ausentes.
Uso: python3 -I validar_contrato_lectura.py <contrato.json> <archivo.csv> [<archivo.geojson>] [--json]
Código de salida: 0 esquema actual/posterior válido | 3 esquema anterior o degradado LEGIBLE (no es error) | 1 valores inválidos | 2 archivo inválido (estructura)."""
import csv, io, json, re, sys
def cargar(contrato_path): return json.load(open(contrato_path, encoding="utf-8"))
RE = {"entero": r"-?\d+", "decimal": r"-?\d+(\.\d+)?([eE][-+]?\d+)?", "fecha": r"\d{4}-\d{2}-\d{2}"}
def tipo_ok(t, v):
    if t in ("texto", "identificador", "lista_pipe"): return True
    if t == "entero": return re.fullmatch(RE["entero"], v) is not None
    if t in ("decimal", "numero"): return re.fullmatch(RE["decimal"], v) is not None
    if t == "booleano": return v.lower() in ("true", "false")
    if t == "fecha": return re.fullmatch(RE["fecha"], v) is not None
    return True
def estado_cat(est, v): return any(v == x or ("<N>" in x and re.fullmatch(re.escape(x).replace("<N>", r"\d+").replace("\\<N\\>", r"\d+"), v)) for x in est)
def clasificar(cabecera, C):
    decl = [e["columna"] for e in C["exportado"]["csv_columnas"]]; S, D = set(cabecera), set(decl)
    if S == D: return "ESQUEMA_ACTUAL", None
    if D < S: return "ESQUEMA_POSTERIOR_O_EXTENDIDO", sorted(S - D)
    if S <= D:
        for f in C["esquemas"]["familias_conocidas"]:
            if S == D - set(f["columnas_ausentes_respecto_del_actual"]): return "ESQUEMA_ANTERIOR_RECONOCIDO", f["id"]
        return "ESQUEMA_DEGRADADO_NO_RECONOCIDO", None
    return "ESQUEMA_DEGRADADO_NO_RECONOCIDO", sorted(S - D)   # mezcla: faltan y sobran
def validar_csv(C, path=None, *, contenido=None):
    R = {"archivo": "CSV", "clase": None, "familia": None, "errores": [], "advertencias": [], "capacidades": {}, "filas": 0}
    try: txt = (contenido if contenido is not None else open(path, "rb").read()).decode("utf-8-sig")
    except Exception as e: R["clase"] = "ARCHIVO_INVALIDO"; R["errores"].append("DECODIFICACION: " + str(e)[:80]); return R, 2
    if not txt.strip(): R["clase"] = "ARCHIVO_INVALIDO"; R["errores"].append("ARCHIVO_VACIO"); return R, 2
    rows = list(csv.reader(io.StringIO(txt, newline="")))
    cab = rows[0]
    if len(set(cab)) != len(cab) or any(c == "" for c in cab): R["clase"] = "ARCHIVO_INVALIDO"; R["errores"].append("ENCABEZADO_INVALIDO (vacío o columnas repetidas)"); return R, 2
    if any(len(r) != len(cab) for r in rows[1:]): R["clase"] = "ARCHIVO_INVALIDO"; R["errores"].append("FILAS_CON_CANTIDAD_DE_CAMPOS_DISTINTA"); return R, 2
    nuc = [n for n in C["nucleo_de_lectura"] if n not in cab]
    if nuc: R["clase"] = "ARCHIVO_INVALIDO"; R["errores"].append("FALTA_NUCLEO_DE_LECTURA: " + ",".join(nuc)); return R, 2
    if len(rows) < 2: R["clase"] = "ARCHIVO_INVALIDO"; R["errores"].append("SIN_FILAS"); return R, 2
    data = [dict(zip(cab, r)) for r in rows[1:]]; R["filas"] = len(data)
    ids = [d["id_unico"] for d in data]
    if any(i == "" for i in ids) or len(set(ids)) != len(ids): R["clase"] = "ARCHIVO_INVALIDO"; R["errores"].append("ID_UNICO_VACIO_O_REPETIDO"); return R, 2
    clase, extra = clasificar(cab, C); R["clase"] = clase
    if clase == "ESQUEMA_ANTERIOR_RECONOCIDO": R["familia"] = extra
    if clase in ("ESQUEMA_POSTERIOR_O_EXTENDIDO", "ESQUEMA_DEGRADADO_NO_RECONOCIDO") and extra: R["advertencias"].append("COLUMNAS_NO_DECLARADAS_IGNORADAS: " + ",".join(extra))
    spec = {e["columna"]: e for e in C["exportado"]["csv_columnas"]}
    for cap, req in C["esquemas"]["capacidades"].items(): R["capacidades"][cap] = "DISPONIBLE" if all(x in cab for x in req) else "NO_DISPONIBLE"
    cnt_est = {}
    for c in cab:
        if c not in spec: continue
        e = spec[c]; ausentes = set(e["ausente"])
        for i, d in enumerate(data):
            v = d[c]
            if v in ausentes: continue
            if v == "":
                R["errores"].append("%s fila %d: vacío no permitido" % (c, i + 2)); continue
            if not tipo_ok(e["tipo"], v): R["errores"].append("%s fila %d: '%s' no es %s" % (c, i + 2, v[:30], e["tipo"])); continue
            est = e.get("estados_conocidos")
            if est and not estado_cat(est, v):
                if e.get("estados_abiertos", True): cnt_est[(c, v)] = cnt_est.get((c, v), 0) + 1
                else: R["errores"].append("%s fila %d: estado '%s' fuera del conjunto cerrado" % (c, i + 2, v[:30]))
    for (c, v), n in sorted(cnt_est.items()): R["advertencias"].append("ESTADO_NO_CATALOGADO %s='%s' (%d filas): mostrar sin interpretar" % (c, v[:40], n))
    # consistencia semántica (advertencias)
    def b(x): return x.lower() == "true"
    for i, d in enumerate(data):
        f = i + 2
        if "SAR_disponible" in d and d["SAR_disponible"].lower() == "false":
            if any(d.get(c, "") != "" for c in cab if re.fullmatch(r"sar_(VV|VH|VH_minus_VV)_(actual|anterior)_dB|sar_delta_.*_dB", c)): R["advertencias"].append("K1 fila %d: SAR_disponible=false con valores SAR" % f)
        if d.get("sar_tipo_comparacion", "") not in ("", "MISMA_ORBITA_SENTIDO_PLATAFORMA") and any(d.get(c, "") != "" for c in ("sar_delta_VV_dB", "sar_delta_VH_dB", "sar_delta_VH_minus_VV_dB")): R["advertencias"].append("K2 fila %d: delta SAR sin comparación comparable" % f)
        if "modalidad_monitoreo" in d and d.get("cobertura_optica_pct", "") not in ("", None) and tipo_ok("decimal", d["cobertura_optica_pct"]):
            p = float(d["cobertura_optica_pct"]); m = "MONITOREO OPTICO" if p >= 80 else ("MONITOREO MIXTO" if p >= 10 else "MONITOREO POR RADAR SAR")
            if d["modalidad_monitoreo"] != m: R["advertencias"].append("K3 fila %d: modalidad '%s' no coincide con cobertura %s" % (f, d["modalidad_monitoreo"], d["cobertura_optica_pct"]))
        if "ndmi_utilizable" in d and "ndre_utilizable" in d and d["ndmi_utilizable"] != "" and d["ndre_utilizable"] != "":
            if d["prioridad"] != "SEGUIMIENTO" and not (b(d["ndmi_utilizable"]) or b(d["ndre_utilizable"])): R["advertencias"].append("K4 fila %d: prioridad %s sin índice utilizable" % (f, d["prioridad"]))
            for ix, nm in (("NDMI", "ndmi"), ("NDRE", "ndre")):
                est = d.get("estado_comparacion_" + ix)
                if est is not None and (est == "NO_UTILIZABLE_ACTUAL") == b(d[nm + "_utilizable"]): R["advertencias"].append("K6 fila %d: estado_comparacion_%s=%s con %s_utilizable=%s" % (f, ix, est, nm, d[nm + "_utilizable"]))
            if d.get("senal_relativa_NDMI") == "BAJA_RELATIVA" and not b(d["ndmi_utilizable"]): R["advertencias"].append("K5 fila %d: BAJA_RELATIVA NDMI sin observación utilizable" % f)
            if d.get("senal_relativa_NDRE") == "BAJA_RELATIVA" and not b(d["ndre_utilizable"]): R["advertencias"].append("K5 fila %d: BAJA_RELATIVA NDRE sin observación utilizable" % f)
    if R["errores"]: return R, 1
    return R, (0 if clase in ("ESQUEMA_ACTUAL", "ESQUEMA_POSTERIOR_O_EXTENDIDO") else 3)
def validar_geojson(C, path):
    R = {"archivo": "GEOJSON", "clase": "GEOJSON_LOTES", "errores": [], "advertencias": [], "features": 0, "features_no_lote_ignoradas": 0}
    try: g = json.load(open(path, encoding="utf-8"))
    except Exception as e: R["clase"] = "ARCHIVO_INVALIDO"; R["errores"].append("JSON_INVALIDO: " + str(e)[:60]); return R, 2
    if g.get("type") != "FeatureCollection" or not isinstance(g.get("features"), list): R["clase"] = "ARCHIVO_INVALIDO"; R["errores"].append("NO_ES_FEATURECOLLECTION"); return R, 2
    decl = {p["propiedad"]: p for p in next(a for a in C["archivos_exportados"] if a["id"] == "GEOJSON_LOTES")["propiedades"]}
    lotes = []
    for ft in g["features"]:
        p = (ft or {}).get("properties") or {}; t = p.get("tipo_geometria")
        if t is not None and t != "LOTE": R["features_no_lote_ignoradas"] += 1; continue
        lotes.append(ft)
    if R["features_no_lote_ignoradas"]: R["advertencias"].append("FEATURES_NO_LOTE_IGNORADAS: %d (versión anterior o archivo interno)" % R["features_no_lote_ignoradas"])
    R["features"] = len(lotes); ids = []
    for i, ft in enumerate(lotes):
        gt = (ft.get("geometry") or {}).get("type")
        if gt not in ("Polygon", "MultiPolygon"): R["errores"].append("feature %d: geometría %s no es Polygon/MultiPolygon" % (i, gt)); continue
        p = ft.get("properties") or {}
        if p.get("id_unico") in (None, ""): R["errores"].append("feature %d: sin id_unico" % i); continue
        ids.append(str(p["id_unico"]))
        for k, v in p.items():
            d = decl.get(k)
            if d is None: R["advertencias"].append("PROPIEDAD_NO_DECLARADA %s" % k) if ("PROPIEDAD_NO_DECLARADA %s" % k) not in R["advertencias"] else None; continue
            if v is None or v == "":
                if not d["anulable"]: R["errores"].append("feature %d: %s nulo no permitido" % (i, k))
                continue
            t = d["tipo"]; ok = (t in ("texto", "identificador")) or (t == "booleano" and isinstance(v, bool)) or (t == "entero" and isinstance(v, int) and not isinstance(v, bool)) \
                or (t == "decimal" and isinstance(v, (int, float)) and not isinstance(v, bool)) or (t == "fecha" and isinstance(v, str) and re.fullmatch(RE["fecha"], v)) \
                or (t == "fecha_o_SIN_DATOS" and isinstance(v, str) and (v == "SIN_DATOS" or re.fullmatch(RE["fecha"], v)))
            if not ok: R["errores"].append("feature %d: %s=%r no es %s" % (i, k, v, t))
    if len(set(ids)) != len(ids): R["errores"].append("ID_UNICO_REPETIDO_ENTRE_LOTES")
    if not lotes: R["errores"].append("SIN_FEATURES_DE_LOTE"); R["clase"] = "ARCHIVO_INVALIDO"; return R, 2
    return R, (1 if R["errores"] else 0)
def main(a):
    js = "--json" in a; a = [x for x in a if x != "--json"]; C = cargar(a[0]); rc = 0; res = []
    r, c = validar_csv(C, a[1]); res.append(r); rc = max(rc, c) if c != 3 else rc or 3
    if len(a) > 2: r2, c2 = validar_geojson(C, a[2]); res.append(r2); rc = 2 if 2 in (c, c2) else (1 if 1 in (c, c2) else (3 if 3 in (c, c2) else 0))
    else: rc = c
    for r in res:
        print("%s: clase=%s%s | filas/features=%s | errores=%d | advertencias=%d" % (r["archivo"], r["clase"], (" (" + r["familia"] + ")") if r.get("familia") else "", r.get("filas", r.get("features")), len(r["errores"]), len(r["advertencias"])))
        for e in r["errores"][:8]: print("  ERROR:", e)
        for w in r["advertencias"][:5]: print("  AVISO:", w)
        if r.get("capacidades"): print("  capacidades:", ", ".join("%s=%s" % (k, v) for k, v in r["capacidades"].items() if v != "DISPONIBLE") or "todas disponibles")
    if js: print(json.dumps(res, ensure_ascii=False))
    return rc
if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
