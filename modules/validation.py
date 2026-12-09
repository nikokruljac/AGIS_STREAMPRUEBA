import pandas as pd

import json
from pathlib import Path
from .validar_contrato_lectura import validar_csv as validar_contrato

CONTRACT = json.loads(Path(__file__).with_name("contrato_lectura.json").read_text(encoding="utf-8"))
GRID_COLUMNS = {"sar_grilla_id", "sar_grilla_version", "sar_grilla_crs", "sar_grilla_transform"}
REQUIRED_COLUMNS = [c["columna"] for c in CONTRACT["exportado"]["csv_columnas"] if c["columna"] not in GRID_COLUMNS]
VALID_PRIORITIES = {"PRIORIDAD ALTA", "PRIORIDAD MEDIA", "SEGUIMIENTO"}


def _normalized_ids(values):
    return values.astype(str)


def validate_csv(df):
    # El lector acepta esquemas históricos; este generador comercial aún
    # requiere el esquema completo para no inventar capacidades faltantes.
    report = df.attrs.get("contrato_agis")
    if report is None:
        return ["El CSV debe pasar por el lector del contrato AGIS."]
    missing = [c for c in REQUIRED_COLUMNS if c not in df]
    if missing:
        return ["CSV legible pero no habilitado para este PDF: faltan " + ", ".join(missing)]
    return list(report["errores"])


def contract_warnings(df):
    return df.attrs.get("contrato_agis", {}).get("advertencias", [])


def validate_geojson_ids(df, gdf):
    errors = []
    if "tipo_geometria" not in gdf or not gdf["tipo_geometria"].eq("LOTE").all():
        errors.append("GeoJSON comercial: solo se admiten geometrías LOTE.")
    if not gdf.geometry.geom_type.isin(["Polygon", "MultiPolygon"]).all():
        errors.append("GeoJSON comercial: solo polígonos.")
    if _normalized_ids(gdf["id_unico"]).duplicated().any():
        errors.append("GeoJSON con identificadores duplicados.")
    csv_ids = set(_normalized_ids(df["id_unico"]))
    geo_ids = set(_normalized_ids(gdf["id_unico"]))
    only_csv = sorted(csv_ids - geo_ids)
    only_geo = sorted(geo_ids - csv_ids)
    if only_csv:
        errors.append(
            f"Hay {len(only_csv)} id_unico del CSV que no aparecen en GeoJSON "
            f"(ej.: {', '.join(only_csv[:8])})."
        )
    if only_geo:
        errors.append(
            f"Hay {len(only_geo)} id_unico del GeoJSON que no aparecen en CSV "
            f"(ej.: {', '.join(only_geo[:8])})."
        )
    return errors


def validate_raster_contract(raster):
    errors = []
    data = raster.get("data")
    if data is None or getattr(data, "ndim", 0) != 3:
        return ["El TIFF no tiene una estructura de bandas válida."]
    if data.shape[0] not in (1, 2, 3):
        errors.append(f"El TIFF debe tener 1, 2 o 3 bandas; tiene {data.shape[0]}.")
    if not data.shape[1] or not data.shape[2]:
        errors.append("El TIFF no contiene píxeles.")
    if raster.get("crs") is None:
        errors.append("El TIFF no declara CRS.")
    if data.size and not pd.notna(data).any():
        errors.append("El TIFF no contiene valores numéricos válidos.")
    return errors


def summary(df):
    counts = df["prioridad"].fillna("").astype(str).str.strip().value_counts()
    return {
        "total": len(df),
        "alta": int(counts.get("PRIORIDAD ALTA", 0)),
        "media": int(counts.get("PRIORIDAD MEDIA", 0)),
        "seguimiento": int(counts.get("SEGUIMIENTO", 0)),
        "sin_clasificar": int(len(df) - sum(
            counts.get(k, 0) for k in VALID_PRIORITIES
        )),
    }


def validate_execution(df, gdf, filenames):
    """Comprueba fechas disponibles; el TIFF solo acredita fecha por nombre."""
    import re
    errors, warnings = [], []
    dates = {}
    for field in ('periodo_inicio', 'periodo_fin'):
        values = pd.to_datetime(df[field], errors='coerce')
        if values.isna().any() or values.dt.date.nunique() != 1:
            errors.append(f'El CSV debe tener una única fecha válida en {field}.')
        else:
            dates[field] = values.iloc[0].date()
    if len(dates) != 2:
        return errors, warnings
    end = dates['periodo_fin']
    if dates['periodo_inicio'] > end:
        errors.append('El inicio del período es posterior al fin.')
    if 'fecha_monitoreo' in gdf:
        values = pd.to_datetime(gdf['fecha_monitoreo'], errors='coerce')
        if values.isna().any() or not values.dt.date.eq(end).all():
            errors.append('La fecha de monitoreo del GeoJSON no coincide con el fin del CSV.')
    else:
        warnings.append('GeoJSON sin fecha_monitoreo: fecha interna no verificable.')
    for label, name in filenames.items():
        found = re.findall(r'\d{4}-\d{2}-\d{2}', name)
        if not found:
            warnings.append(f'{label}: nombre sin fecha verificable.')
        elif set(found) != {end.isoformat()}:
            errors.append(f'{label}: fecha del nombre distinta del fin del CSV ({end}).')
    if 'tipo_geometria' in gdf:
        lots = gdf[gdf['tipo_geometria'].eq('LOTE')].copy()
        lots['_id'] = _normalized_ids(lots['id_unico'])
        if lots['_id'].duplicated().any() or set(lots['_id']) != set(_normalized_ids(df['id_unico'])):
            errors.append('Debe existir exactamente una geometría LOTE por registro CSV.')
    for field in ('lote', 'cultivo', 'establecimiento', 'prioridad'):
        if field in gdf and field in df:
            lookup = dict(zip(_normalized_ids(df['id_unico']), df[field].astype(str).str.strip()))
            expected = _normalized_ids(gdf['id_unico']).map(lookup)
            if not expected.eq(gdf[field].astype(str).str.strip()).all():
                errors.append(f'CSV y GeoJSON difieren en {field} por id_unico.')
    if 'cliente' in df and 'cliente' in gdf:
        a = set(df['cliente'].dropna().astype(str).str.strip())
        b = set(gdf['cliente'].dropna().astype(str).str.strip())
        if len(a) != 1 or len(b) != 1:
            errors.append('Identificación de cliente no unívoca.')
        elif a != b:
            warnings.append('Nombre de cliente distinto entre CSV y GeoJSON. Se usa el nombre comercial del CSV; verificar que sea el mismo cliente.')
    return errors, warnings
