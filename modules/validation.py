import pandas as pd

REQUIRED_COLUMNS = [
    "id_unico", "lote", "establecimiento", "cultivo", "campania",
    "periodo_inicio", "periodo_fin", "ultima_pasada_S2", "ultima_pasada_S1",
    "prioridad", "fundamento_prioridad", "tipo_interpretacion",
    "nivel_interpretacion", "hallazgo_agis", "hipotesis_agis", "que_revisar",
    "hipotesis_alternativas", "fundamento_interpretacion", "limitaciones",
    "ndmi", "ndre", "senal_relativa_NDMI", "senal_relativa_NDRE",
    "convergencia", "lineas_evidencia_utilizables", "SAR_disponible",
    "observaciones_referencia_NDMI", "observaciones_referencia_NDRE",
    "minimo_observaciones_referencia", "fecha_exportacion"
]
VALID_PRIORITIES = {"PRIORIDAD ALTA", "PRIORIDAD MEDIA", "SEGUIMIENTO"}


def _normalized_ids(values):
    return values.astype(str).str.strip()


def validate_csv(df):
    errors = []
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        errors.append("Faltan columnas del contrato AGIS: " + ", ".join(missing))
        return errors
    if df.empty:
        errors.append("El CSV no contiene registros.")
        return errors

    ids = _normalized_ids(df["id_unico"])
    if ids.isna().any() or ids.eq("").any() or ids.str.lower().eq("nan").any():
        errors.append("Hay registros sin id_unico.")
    if ids.duplicated().any():
        examples = ids[ids.duplicated(keep=False)].unique()[:8].tolist()
        errors.append("Hay id_unico duplicados: " + ", ".join(examples))

    for field in ("lote", "establecimiento", "prioridad"):
        vals = df[field].fillna("").astype(str).str.strip()
        if vals.eq("").any():
            errors.append(f"Hay registros sin el campo {field}.")

    priorities = set(df["prioridad"].dropna().astype(str).str.strip().unique())
    unknown = sorted(priorities - VALID_PRIORITIES)
    if unknown:
        errors.append("Hay prioridades no reconocidas: " + ", ".join(unknown))

    for field in ("periodo_inicio", "periodo_fin", "fecha_exportacion"):
        parsed = pd.to_datetime(df[field], errors="coerce")
        invalid = df[field].notna() & parsed.isna()
        if invalid.any():
            errors.append(f"Hay fechas inválidas en {field}.")


    sar_mask = df["SAR_disponible"].astype(str).str.strip().str.lower().isin(
        ["true", "1", "sí", "si", "yes"]
    )
    sar_fields = [
        "sar_VV_actual_dB", "sar_VV_anterior_dB", "sar_delta_VV_dB",
        "sar_VH_actual_dB", "sar_VH_anterior_dB", "sar_delta_VH_dB",
        "sar_VH_minus_VV_actual_dB", "sar_VH_minus_VV_anterior_dB",
        "sar_delta_VH_minus_VV_dB",
    ]
    if sar_mask.any():
        missing_sar = [field for field in sar_fields if field not in df.columns]
        if missing_sar:
            errors.append(
                "El CSV declara evidencia SAR, pero faltan columnas del contrato trivariado: "
                + ", ".join(missing_sar)
            )
        else:
            for field in sar_fields:
                raw = df.loc[sar_mask, field]
                if (raw.notna() & pd.to_numeric(raw, errors="coerce").isna()).any():
                    errors.append(f"Valor SAR no numérico en {field}.")
    spatial = {"NO_EVALUABLE_ESPACIAL", "SIN_EVIDENCIA_OPTICA_SUFICIENTE", "ANALISIS_ESPACIAL_NO_REALIZADO", "ANALISIS_ESPACIAL_LIMITADO_SIN_RESULTADO_COMERCIAL"}
    required_r4 = ["estado_analisis_espacial", "nota_espacial", "anomalia_tendencia_NDMI", "anomalia_tendencia_NDRE", "referencia_temporal_estado", "ndmi_utilizable", "ndre_utilizable"]
    missing_r4 = [k for k in required_r4 if k not in df]
    if missing_r4:
        errors.append("Faltan campos R4: " + ", ".join(missing_r4))
    else:
        if not df["estado_analisis_espacial"].isin(spatial).all():
            errors.append("Estado espacial R4 ausente o desconocido.")
        if df["nota_espacial"].fillna("").astype(str).str.strip().eq("").any():
            errors.append("Falta nota espacial R4.")

    return errors


def validate_geojson_ids(df, gdf):
    errors = []
    if "tipo_geometria" not in gdf or not gdf["tipo_geometria"].eq("LOTE").all():
        errors.append("GeoJSON comercial: solo se admiten geometrías LOTE.")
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
