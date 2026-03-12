"""
MCP Server local pour Google Search Console + Google Analytics 4.
Transport stdio — conçu pour Claude Code CLI.
Auth par service account Google (pas d'OAuth interactif).
Tout tourne localement, aucune donnée ne sort vers un service tiers.
"""

import os
import json
import sqlite3
import hashlib
import time
from datetime import datetime, timedelta
from typing import Optional
from pathlib import Path
from contextlib import contextmanager

from dotenv import load_dotenv

# Google APIs
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

# Google Analytics Data API
from google.analytics.data_v1beta import BetaAnalyticsDataClient
from google.analytics.data_v1beta.types import (
    RunReportRequest,
    DateRange,
    Dimension,
    Metric,
    FilterExpression,
    Filter,
)

# MCP
from mcp.server.fastmcp import FastMCP

# =============================================================================
# CONFIGURATION
# =============================================================================

load_dotenv()

CREDENTIALS_PATH = os.environ.get(
    "GSC_CREDENTIALS_PATH", "./credentials/service_account.json"
)
DATA_STATE = os.environ.get("GSC_DATA_STATE", "all")
CACHE_TTL_HOURS = int(os.environ.get("GSC_CACHE_TTL_HOURS", "6"))
MAX_ROWS = int(os.environ.get("GSC_MAX_ROWS", "25000"))
GA4_PROPERTY_ID = os.environ.get("GA4_PROPERTY_ID", "")

CACHE_DB_PATH = os.environ.get("GSC_CACHE_DB_PATH", "./cache/gsc_cache.db")

# GSC scopes
GSC_SCOPES = [
    "https://www.googleapis.com/auth/webmasters.readonly",
    "https://www.googleapis.com/auth/indexing",
]

# GA4 scopes
GA4_SCOPES = [
    "https://www.googleapis.com/auth/analytics.readonly",
]

# =============================================================================
# CACHE SQLite
# =============================================================================


def _init_cache():
    """Initialise la base de cache SQLite."""
    Path(CACHE_DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(CACHE_DB_PATH)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cache (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            created_at REAL NOT NULL
        )
    """
    )
    conn.commit()
    conn.close()


_init_cache()


def _cache_key(prefix: str, **kwargs) -> str:
    """Génère une clé de cache déterministe."""
    raw = f"{prefix}:{json.dumps(kwargs, sort_keys=True)}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _cache_get(key: str) -> Optional[dict]:
    """Récupère une entrée du cache si elle n'a pas expiré."""
    if CACHE_TTL_HOURS <= 0:
        return None
    conn = sqlite3.connect(CACHE_DB_PATH)
    row = conn.execute(
        "SELECT value, created_at FROM cache WHERE key = ?", (key,)
    ).fetchone()
    conn.close()
    if row:
        age_hours = (time.time() - row[1]) / 3600
        if age_hours < CACHE_TTL_HOURS:
            return json.loads(row[0])
    return None


def _cache_set(key: str, value: dict):
    """Stocke une entrée dans le cache."""
    if CACHE_TTL_HOURS <= 0:
        return
    conn = sqlite3.connect(CACHE_DB_PATH)
    conn.execute(
        "INSERT OR REPLACE INTO cache (key, value, created_at) VALUES (?, ?, ?)",
        (key, json.dumps(value), time.time()),
    )
    conn.commit()
    conn.close()


# =============================================================================
# AUTH — SERVICE ACCOUNT
# =============================================================================


def _get_credentials():
    """Charge les credentials du service account."""
    path = Path(CREDENTIALS_PATH)
    if not path.exists():
        raise FileNotFoundError(
            f"Service account introuvable : {CREDENTIALS_PATH}\n"
            "Placez votre fichier service_account.json dans ./credentials/"
        )
    return service_account.Credentials.from_service_account_file(
        str(path), scopes=GSC_SCOPES + GA4_SCOPES
    )


def _get_gsc_service():
    """Retourne le service GSC."""
    credentials = _get_credentials()
    return build("searchconsole", "v1", credentials=credentials)


def _get_indexing_service():
    """Retourne le service Indexing API."""
    credentials = _get_credentials()
    return build("indexing", "v3", credentials=credentials)


def _get_ga4_client() -> BetaAnalyticsDataClient:
    """Retourne le client GA4 Data API."""
    credentials = _get_credentials()
    return BetaAnalyticsDataClient(credentials=credentials)


def _resolve_ga4_property(property_id: Optional[str] = None) -> str:
    """Résout le property_id GA4."""
    pid = property_id or GA4_PROPERTY_ID
    if not pid:
        raise ValueError(
            "Définissez GA4_PROPERTY_ID dans votre .env ou passez property_id "
            "en paramètre. Format : identifiant numérique de votre propriété GA4 "
            "(Settings > Property Settings dans GA4)"
        )
    # Enlever le préfixe si présent
    pid = pid.replace("properties/", "")
    return f"properties/{pid}"


# =============================================================================
# HELPERS
# =============================================================================


def _date_range(days: int, end_offset: int = 0):
    """Calcule start_date et end_date."""
    end = datetime.now().date() - timedelta(days=end_offset)
    start = end - timedelta(days=days)
    return start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")


# =============================================================================
# MCP SERVER
# =============================================================================

mcp = FastMCP("gsc-local")


# =============================================================================
# OUTILS GSC
# =============================================================================


@mcp.tool()
async def list_properties() -> str:
    """Liste toutes les propriétés GSC accessibles par le service account."""
    try:
        service = _get_gsc_service()
        site_list = service.sites().list().execute()
        sites = site_list.get("siteEntry", [])

        if not sites:
            return (
                "Aucune propriété trouvée.\n"
                "Vérifiez que le service account a été ajouté comme utilisateur "
                "dans Search Console > Settings > Users and permissions."
            )

        lines = ["# Propriétés Search Console\n"]
        for site in sites:
            url = site.get("siteUrl", "?")
            perm = site.get("permissionLevel", "?")
            lines.append(f"- **{url}** ({perm})")
        return "\n".join(lines)
    except Exception as e:
        return f"Erreur list_properties : {e}"


@mcp.tool()
async def get_search_analytics(
    site_url: str,
    days: int = 28,
    start_date: str = "",
    end_date: str = "",
    dimensions: str = "query",
    row_limit: int = 25,
    search_type: str = "web",
) -> str:
    """
    Données de recherche GSC (clicks, impressions, CTR, position).

    Args:
        site_url: URL du site (ex: sc-domain:botmind.io ou https://botmind.io/)
        days: Nombre de jours (ignoré si start_date/end_date fournis)
        start_date: Date de début YYYY-MM-DD (optionnel)
        end_date: Date de fin YYYY-MM-DD (optionnel)
        dimensions: query, page, device, country, date — séparés par virgule
        row_limit: Nombre de lignes (défaut 25, max 25000)
        search_type: web, image, video, news, discover, googleNews
    """
    try:
        if start_date and end_date:
            sd, ed = start_date, end_date
        else:
            sd, ed = _date_range(days)

        dim_list = [d.strip() for d in dimensions.split(",")]
        limit = min(row_limit, MAX_ROWS)

        ck = _cache_key("search_analytics", site=site_url, sd=sd, ed=ed,
                        dims=dimensions, limit=limit, st=search_type)
        cached = _cache_get(ck)
        if cached:
            return cached["result"]

        service = _get_gsc_service()
        body = {
            "startDate": sd,
            "endDate": ed,
            "dimensions": dim_list,
            "rowLimit": limit,
            "dataState": DATA_STATE,
            "type": search_type,
        }

        response = service.searchanalytics().query(
            siteUrl=site_url, body=body
        ).execute()

        if not response.get("rows"):
            return f"Aucune donnée pour {site_url} entre {sd} et {ed}."

        header = [d.capitalize() for d in dim_list] + [
            "Clicks", "Impr", "CTR", "Pos"
        ]
        lines = [
            f"# Search Analytics : {site_url}",
            f"*{sd} → {ed}*\n",
            "| " + " | ".join(header) + " |",
            "|" + "|".join(["---"] * len(header)) + "|",
        ]

        for row in response["rows"]:
            data = [str(k)[:60] for k in row.get("keys", [])]
            data.extend([
                f"{row.get('clicks', 0):,}",
                f"{row.get('impressions', 0):,}",
                f"{row.get('ctr', 0) * 100:.1f}%",
                f"{row.get('position', 0):.1f}",
            ])
            lines.append("| " + " | ".join(data) + " |")

        result = "\n".join(lines)
        _cache_set(ck, {"result": result})
        return result
    except Exception as e:
        return f"Erreur get_search_analytics : {e}"


@mcp.tool()
async def get_performance_overview(site_url: str, days: int = 28) -> str:
    """
    Vue d'ensemble des performances GSC (totaux clicks, impressions, CTR, position).

    Args:
        site_url: URL du site
        days: Nombre de jours (défaut 28)
    """
    try:
        sd, ed = _date_range(days)
        ck = _cache_key("perf_overview", site=site_url, sd=sd, ed=ed)
        cached = _cache_get(ck)
        if cached:
            return cached["result"]

        service = _get_gsc_service()
        body = {
            "startDate": sd,
            "endDate": ed,
            "dimensions": [],
            "rowLimit": 1,
            "dataState": DATA_STATE,
        }
        response = service.searchanalytics().query(
            siteUrl=site_url, body=body
        ).execute()

        if not response.get("rows"):
            return f"Aucune donnée pour {site_url}"

        row = response["rows"][0]
        result = "\n".join([
            f"# Performance : {site_url}",
            f"*{sd} → {ed}*\n",
            "| Métrique | Valeur |",
            "|----------|--------|",
            f"| Clicks | {row.get('clicks', 0):,} |",
            f"| Impressions | {row.get('impressions', 0):,} |",
            f"| CTR | {row.get('ctr', 0) * 100:.2f}% |",
            f"| Position moyenne | {row.get('position', 0):.1f} |",
        ])
        _cache_set(ck, {"result": result})
        return result
    except Exception as e:
        return f"Erreur get_performance_overview : {e}"


@mcp.tool()
async def find_keyword_opportunities(
    site_url: str,
    days: int = 28,
    min_impressions: int = 100,
    max_position: float = 20.0,
    min_position: float = 4.0,
) -> str:
    """
    Quick wins SEO : requêtes avec beaucoup d'impressions mais un potentiel
    d'amélioration (position entre min_position et max_position).

    Args:
        site_url: URL du site
        days: Nombre de jours (défaut 28)
        min_impressions: Minimum d'impressions (défaut 100)
        max_position: Position max (défaut 20)
        min_position: Position min — exclure le top (défaut 4)
    """
    try:
        sd, ed = _date_range(days)
        ck = _cache_key("kw_opps", site=site_url, sd=sd, ed=ed,
                        mini=min_impressions, maxp=max_position, minp=min_position)
        cached = _cache_get(ck)
        if cached:
            return cached["result"]

        service = _get_gsc_service()
        body = {
            "startDate": sd,
            "endDate": ed,
            "dimensions": ["query", "page"],
            "rowLimit": 5000,
            "dataState": DATA_STATE,
        }
        response = service.searchanalytics().query(
            siteUrl=site_url, body=body
        ).execute()

        if not response.get("rows"):
            return f"Aucune donnée pour {site_url}"

        opps = []
        for row in response["rows"]:
            pos = row.get("position", 0)
            impr = row.get("impressions", 0)
            if min_position <= pos <= max_position and impr >= min_impressions:
                ctr = row.get("ctr", 0)
                potential = impr * (1 - ctr) * (1 / pos)
                opps.append({
                    "query": row["keys"][0],
                    "page": row["keys"][1],
                    "clicks": row.get("clicks", 0),
                    "impressions": impr,
                    "ctr": ctr,
                    "position": pos,
                    "potential": potential,
                })

        opps.sort(key=lambda x: x["potential"], reverse=True)

        lines = [
            f"# Quick Wins SEO : {site_url}",
            f"*{sd} → {ed} | Pos {min_position}-{max_position} | Min {min_impressions} impr*\n",
        ]

        if not opps:
            lines.append("Aucune opportunité trouvée. Ajustez les filtres.")
            result = "\n".join(lines)
            _cache_set(ck, {"result": result})
            return result

        lines.append(f"**{len(opps)}** opportunités trouvées. Top 20 :\n")
        lines.append("| Query | Page | Pos | Impr | CTR | Clicks |")
        lines.append("|-------|------|-----|------|-----|--------|")

        for o in opps[:20]:
            page_short = o["page"].split("/")[-1][:30] or o["page"][:30]
            lines.append(
                f"| {o['query'][:40]} | {page_short} | {o['position']:.1f} | "
                f"{o['impressions']:,} | {o['ctr'] * 100:.1f}% | {o['clicks']} |"
            )

        result = "\n".join(lines)
        _cache_set(ck, {"result": result})
        return result
    except Exception as e:
        return f"Erreur find_keyword_opportunities : {e}"


@mcp.tool()
async def get_top_pages(site_url: str, days: int = 28, limit: int = 20) -> str:
    """
    Top pages par clicks.

    Args:
        site_url: URL du site
        days: Nombre de jours (défaut 28)
        limit: Nombre de pages (défaut 20)
    """
    try:
        sd, ed = _date_range(days)
        ck = _cache_key("top_pages", site=site_url, sd=sd, ed=ed, limit=limit)
        cached = _cache_get(ck)
        if cached:
            return cached["result"]

        service = _get_gsc_service()
        body = {
            "startDate": sd,
            "endDate": ed,
            "dimensions": ["page"],
            "rowLimit": limit,
            "dataState": DATA_STATE,
        }
        response = service.searchanalytics().query(
            siteUrl=site_url, body=body
        ).execute()

        if not response.get("rows"):
            return f"Aucune donnée pour {site_url}"

        lines = [
            f"# Top Pages : {site_url}",
            f"*{sd} → {ed}*\n",
            "| # | Page | Clicks | Impr | CTR | Pos |",
            "|---|------|--------|------|-----|-----|",
        ]

        for i, row in enumerate(response["rows"], 1):
            page = row["keys"][0]
            short = page.replace(site_url.rstrip("/"), "")[:50] or page[:50]
            lines.append(
                f"| {i} | {short} | {row.get('clicks', 0):,} | "
                f"{row.get('impressions', 0):,} | "
                f"{row.get('ctr', 0) * 100:.1f}% | {row.get('position', 0):.1f} |"
            )

        result = "\n".join(lines)
        _cache_set(ck, {"result": result})
        return result
    except Exception as e:
        return f"Erreur get_top_pages : {e}"


@mcp.tool()
async def get_device_comparison(site_url: str, days: int = 28) -> str:
    """
    Comparaison des performances par device (mobile, desktop, tablet).

    Args:
        site_url: URL du site
        days: Nombre de jours (défaut 28)
    """
    try:
        sd, ed = _date_range(days)
        ck = _cache_key("device_cmp", site=site_url, sd=sd, ed=ed)
        cached = _cache_get(ck)
        if cached:
            return cached["result"]

        service = _get_gsc_service()
        body = {
            "startDate": sd,
            "endDate": ed,
            "dimensions": ["device"],
            "rowLimit": 10,
            "dataState": DATA_STATE,
        }
        response = service.searchanalytics().query(
            siteUrl=site_url, body=body
        ).execute()

        if not response.get("rows"):
            return f"Aucune donnée device pour {site_url}"

        total_clicks = sum(r.get("clicks", 0) for r in response["rows"])
        lines = [
            f"# Device Comparison : {site_url}",
            f"*{sd} → {ed}*\n",
            "| Device | Clicks | Part | Impr | CTR | Pos |",
            "|--------|--------|------|------|-----|-----|",
        ]

        for row in response["rows"]:
            device = row["keys"][0]
            clicks = row.get("clicks", 0)
            share = (clicks / total_clicks * 100) if total_clicks else 0
            lines.append(
                f"| {device} | {clicks:,} | {share:.1f}% | "
                f"{row.get('impressions', 0):,} | "
                f"{row.get('ctr', 0) * 100:.1f}% | {row.get('position', 0):.1f} |"
            )

        result = "\n".join(lines)
        _cache_set(ck, {"result": result})
        return result
    except Exception as e:
        return f"Erreur get_device_comparison : {e}"


@mcp.tool()
async def get_country_breakdown(
    site_url: str, days: int = 28, limit: int = 15
) -> str:
    """
    Répartition du trafic par pays.

    Args:
        site_url: URL du site
        days: Nombre de jours (défaut 28)
        limit: Nombre de pays (défaut 15)
    """
    try:
        sd, ed = _date_range(days)
        ck = _cache_key("country", site=site_url, sd=sd, ed=ed, limit=limit)
        cached = _cache_get(ck)
        if cached:
            return cached["result"]

        service = _get_gsc_service()
        body = {
            "startDate": sd,
            "endDate": ed,
            "dimensions": ["country"],
            "rowLimit": limit,
            "dataState": DATA_STATE,
        }
        response = service.searchanalytics().query(
            siteUrl=site_url, body=body
        ).execute()

        if not response.get("rows"):
            return f"Aucune donnée pays pour {site_url}"

        total_clicks = sum(r.get("clicks", 0) for r in response["rows"])
        lines = [
            f"# Pays : {site_url}",
            f"*{sd} → {ed}*\n",
            "| Pays | Clicks | Part | Impr | CTR | Pos |",
            "|------|--------|------|------|-----|-----|",
        ]

        for row in response["rows"]:
            country = row["keys"][0]
            clicks = row.get("clicks", 0)
            share = (clicks / total_clicks * 100) if total_clicks else 0
            lines.append(
                f"| {country} | {clicks:,} | {share:.1f}% | "
                f"{row.get('impressions', 0):,} | "
                f"{row.get('ctr', 0) * 100:.1f}% | {row.get('position', 0):.1f} |"
            )

        result = "\n".join(lines)
        _cache_set(ck, {"result": result})
        return result
    except Exception as e:
        return f"Erreur get_country_breakdown : {e}"


@mcp.tool()
async def inspect_url(site_url: str, page_url: str) -> str:
    """
    Inspecter le statut d'indexation d'une URL.

    Args:
        site_url: Propriété GSC (ex: sc-domain:botmind.io)
        page_url: URL à inspecter
    """
    try:
        service = _get_gsc_service()
        body = {"inspectionUrl": page_url, "siteUrl": site_url}
        response = service.urlInspection().index().inspect(body=body).execute()

        if not response or "inspectionResult" not in response:
            return f"Pas de données d'inspection pour {page_url}"

        inspection = response["inspectionResult"]
        idx = inspection.get("indexStatusResult", {})
        verdict = idx.get("verdict", "UNKNOWN")

        lines = [
            f"# Inspection URL : {page_url}\n",
            f"**Verdict :** {verdict}",
            f"**Coverage :** {idx.get('coverageState', '?')}",
            f"**Robots.txt :** {idx.get('robotsTxtState', '?')}",
            f"**Indexation :** {idx.get('indexingState', '?')}",
        ]
        if "lastCrawlTime" in idx:
            lines.append(f"**Dernier crawl :** {idx['lastCrawlTime']}")
        if "googleCanonical" in idx:
            lines.append(f"**Canonical Google :** {idx['googleCanonical']}")

        return "\n".join(lines)
    except Exception as e:
        return f"Erreur inspect_url : {e}"


@mcp.tool()
async def get_sitemaps(site_url: str) -> str:
    """
    Liste les sitemaps d'une propriété.

    Args:
        site_url: Propriété GSC
    """
    try:
        service = _get_gsc_service()
        sitemaps = service.sitemaps().list(siteUrl=site_url).execute()

        if not sitemaps.get("sitemap"):
            return f"Aucun sitemap pour {site_url}"

        lines = [
            f"# Sitemaps : {site_url}\n",
            "| Sitemap | URLs | Statut |",
            "|---------|------|--------|",
        ]

        for sm in sitemaps["sitemap"]:
            path = sm.get("path", "?").split("/")[-1][:40]
            errors = sm.get("errors", 0)
            status = "OK" if errors == 0 else f"{errors} erreurs"
            url_count = "N/A"
            for c in sm.get("contents", []):
                if c.get("type") == "web":
                    url_count = str(c.get("submitted", 0))
                    break
            lines.append(f"| {path} | {url_count} | {status} |")

        return "\n".join(lines)
    except Exception as e:
        return f"Erreur get_sitemaps : {e}"


@mcp.tool()
async def submit_sitemap(site_url: str, sitemap_url: str) -> str:
    """
    Soumet un sitemap à Google.

    Args:
        site_url: Propriété GSC
        sitemap_url: URL complète du sitemap
    """
    try:
        service = _get_gsc_service()
        service.sitemaps().submit(
            siteUrl=site_url, feedpath=sitemap_url
        ).execute()
        return f"Sitemap soumis : {sitemap_url}\nGoogle le traitera sous peu."
    except Exception as e:
        return f"Erreur submit_sitemap : {e}"


@mcp.tool()
async def request_indexing(url: str) -> str:
    """
    Demander l'indexation d'une URL via l'Indexing API.
    Fonctionne principalement pour les pages JobPosting et BroadcastEvent.

    Args:
        url: URL à indexer
    """
    try:
        service = _get_indexing_service()
        body = {"url": url, "type": "URL_UPDATED"}
        service.urlNotifications().publish(body=body).execute()
        return (
            f"Demande d'indexation envoyée pour : {url}\n\n"
            "Note : l'Indexing API fonctionne principalement pour les pages "
            "JobPosting et BroadcastEvent."
        )
    except HttpError as e:
        if e.resp.status == 403:
            return (
                "Permission refusée.\n"
                "1. Activez l'Indexing API dans Google Cloud Console\n"
                "2. Vérifiez la propriété dans Search Console\n"
                "3. L'API fonctionne surtout pour JobPosting/BroadcastEvent"
            )
        return f"Erreur request_indexing : {e}"
    except Exception as e:
        return f"Erreur request_indexing : {e}"


@mcp.tool()
async def export_analytics(
    site_url: str,
    days: int = 28,
    dimensions: str = "query",
    format: str = "csv",
    row_limit: int = 500,
) -> str:
    """
    Exporte les données GSC en CSV ou JSON.

    Args:
        site_url: URL du site
        days: Nombre de jours (défaut 28)
        dimensions: Dimensions (query, page, device, country, date)
        format: csv ou json (défaut csv)
        row_limit: Nombre max de lignes (défaut 500)
    """
    try:
        sd, ed = _date_range(days)
        dim_list = [d.strip() for d in dimensions.split(",")]
        limit = min(row_limit, MAX_ROWS)

        service = _get_gsc_service()
        body = {
            "startDate": sd,
            "endDate": ed,
            "dimensions": dim_list,
            "rowLimit": limit,
            "dataState": DATA_STATE,
        }
        response = service.searchanalytics().query(
            siteUrl=site_url, body=body
        ).execute()

        if not response.get("rows"):
            return f"Aucune donnée à exporter pour {site_url}"

        rows = response["rows"]

        if format.lower() == "json":
            export_data = []
            for row in rows:
                item = {}
                for i, dim in enumerate(dim_list):
                    item[dim] = row["keys"][i] if i < len(row["keys"]) else ""
                item["clicks"] = row.get("clicks", 0)
                item["impressions"] = row.get("impressions", 0)
                item["ctr"] = round(row.get("ctr", 0) * 100, 2)
                item["position"] = round(row.get("position", 0), 1)
                export_data.append(item)
            return f"```json\n{json.dumps(export_data, indent=2)}\n```"
        else:
            csv_lines = []
            header = dim_list + ["clicks", "impressions", "ctr", "position"]
            csv_lines.append(",".join(header))
            for row in rows:
                vals = []
                for i, dim in enumerate(dim_list):
                    v = str(row["keys"][i]) if i < len(row["keys"]) else ""
                    v = v.replace('"', '""')
                    if "," in v or '"' in v:
                        v = f'"{v}"'
                    vals.append(v)
                vals.extend([
                    str(row.get("clicks", 0)),
                    str(row.get("impressions", 0)),
                    f"{row.get('ctr', 0) * 100:.2f}",
                    f"{row.get('position', 0):.1f}",
                ])
                csv_lines.append(",".join(vals))
            return f"```csv\n" + "\n".join(csv_lines) + "\n```"
    except Exception as e:
        return f"Erreur export_analytics : {e}"


@mcp.tool()
async def detect_cannibalization(
    site_url: str, days: int = 90, limit: int = 200
) -> str:
    """
    Détecte la cannibalisation de mots-clés : requêtes pour lesquelles
    plusieurs pages se positionnent, diluant le trafic.

    Args:
        site_url: URL du site
        days: Nombre de jours (défaut 90)
        limit: Nombre de queries à analyser (défaut 200)
    """
    try:
        sd, ed = _date_range(days)
        ck = _cache_key("cannib", site=site_url, sd=sd, ed=ed, limit=limit)
        cached = _cache_get(ck)
        if cached:
            return cached["result"]

        service = _get_gsc_service()
        body = {
            "startDate": sd,
            "endDate": ed,
            "dimensions": ["query", "page"],
            "rowLimit": min(limit * 10, MAX_ROWS),
            "dataState": DATA_STATE,
        }
        response = service.searchanalytics().query(
            siteUrl=site_url, body=body
        ).execute()

        if not response.get("rows"):
            return f"Aucune donnée pour {site_url}"

        # Grouper par query
        query_pages: dict = {}
        for row in response["rows"]:
            q = row["keys"][0]
            p = row["keys"][1]
            if q not in query_pages:
                query_pages[q] = []
            query_pages[q].append({
                "page": p,
                "clicks": row.get("clicks", 0),
                "impressions": row.get("impressions", 0),
                "position": row.get("position", 0),
            })

        # Filtrer les queries avec 2+ pages
        cannibalized = {
            q: pages for q, pages in query_pages.items() if len(pages) >= 2
        }

        if not cannibalized:
            return f"Aucune cannibalisation détectée sur {site_url}."

        # Trier par nombre d'impressions total
        sorted_queries = sorted(
            cannibalized.items(),
            key=lambda x: sum(p["impressions"] for p in x[1]),
            reverse=True,
        )[:30]

        lines = [
            f"# Cannibalisation : {site_url}",
            f"*{sd} → {ed}*\n",
            f"**{len(cannibalized)}** queries cannibalisées détectées. Top 30 :\n",
        ]

        for query, pages in sorted_queries:
            pages_sorted = sorted(pages, key=lambda x: x["clicks"], reverse=True)
            total_impr = sum(p["impressions"] for p in pages)
            lines.append(f"\n### \"{query}\" ({len(pages)} pages, {total_impr:,} impr)")
            lines.append("| Page | Clicks | Impr | Pos |")
            lines.append("|------|--------|------|-----|")
            for p in pages_sorted:
                short = p["page"].split("/")[-1][:40] or p["page"][:40]
                lines.append(
                    f"| {short} | {p['clicks']} | {p['impressions']:,} | "
                    f"{p['position']:.1f} |"
                )
            # Recommandation
            if pages_sorted[0]["position"] < 10:
                lines.append(
                    f"→ Consolider vers **{pages_sorted[0]['page'].split('/')[-1][:30]}** "
                    "(meilleure position). Rediriger ou canonicaliser les autres."
                )
            else:
                lines.append(
                    "→ Aucune page n'est en top 10. Fusionner le contenu "
                    "en une seule page forte."
                )

        result = "\n".join(lines)
        _cache_set(ck, {"result": result})
        return result
    except Exception as e:
        return f"Erreur detect_cannibalization : {e}"


@mcp.tool()
async def cache_status() -> str:
    """Affiche le statut du cache local (nombre d'entrées, taille, TTL)."""
    try:
        conn = sqlite3.connect(CACHE_DB_PATH)
        row = conn.execute("SELECT COUNT(*), MIN(created_at), MAX(created_at) FROM cache").fetchone()
        conn.close()

        count = row[0] if row else 0
        if count == 0:
            return "Cache vide."

        oldest = datetime.fromtimestamp(row[1]).strftime("%Y-%m-%d %H:%M")
        newest = datetime.fromtimestamp(row[2]).strftime("%Y-%m-%d %H:%M")
        db_size = Path(CACHE_DB_PATH).stat().st_size / 1024

        return "\n".join([
            "# Statut du cache\n",
            f"| Paramètre | Valeur |",
            f"|-----------|--------|",
            f"| Entrées | {count} |",
            f"| TTL | {CACHE_TTL_HOURS}h |",
            f"| Plus ancienne | {oldest} |",
            f"| Plus récente | {newest} |",
            f"| Taille DB | {db_size:.1f} Ko |",
        ])
    except Exception as e:
        return f"Erreur cache_status : {e}"


@mcp.tool()
async def invalidate_cache() -> str:
    """Vide entièrement le cache local."""
    try:
        conn = sqlite3.connect(CACHE_DB_PATH)
        conn.execute("DELETE FROM cache")
        conn.commit()
        conn.close()
        return "Cache vidé."
    except Exception as e:
        return f"Erreur invalidate_cache : {e}"


# =============================================================================
# OUTILS GA4
# =============================================================================


@mcp.tool()
async def ga4_get_overview(
    property_id: str = "", days: int = 30
) -> str:
    """
    Vue d'ensemble GA4 : sessions, utilisateurs, pageviews, taux de rebond,
    durée moyenne de session, conversions (si configurées).

    Args:
        property_id: ID de propriété GA4 (optionnel si GA4_PROPERTY_ID défini)
        days: Nombre de jours (défaut 30)
    """
    try:
        prop = _resolve_ga4_property(property_id)
        client = _get_ga4_client()

        sd, ed = _date_range(days)
        ck = _cache_key("ga4_overview", prop=prop, sd=sd, ed=ed)
        cached = _cache_get(ck)
        if cached:
            return cached["result"]

        request = RunReportRequest(
            property=prop,
            date_ranges=[DateRange(start_date=sd, end_date=ed)],
            metrics=[
                Metric(name="sessions"),
                Metric(name="totalUsers"),
                Metric(name="screenPageViews"),
                Metric(name="bounceRate"),
                Metric(name="averageSessionDuration"),
                Metric(name="conversions"),
            ],
        )
        response = client.run_report(request)

        if not response.rows:
            return f"Aucune donnée GA4 pour {prop}"

        row = response.rows[0]
        values = [v.value for v in row.metric_values]

        lines = [
            f"# GA4 Overview : {prop}",
            f"*{sd} → {ed}*\n",
            "| Métrique | Valeur |",
            "|----------|--------|",
            f"| Sessions | {int(float(values[0])):,} |",
            f"| Utilisateurs | {int(float(values[1])):,} |",
            f"| Pages vues | {int(float(values[2])):,} |",
            f"| Taux de rebond | {float(values[3]) * 100:.1f}% |",
            f"| Durée moy. session | {float(values[4]):.0f}s |",
            f"| Conversions | {int(float(values[5])):,} |",
        ]

        result = "\n".join(lines)
        _cache_set(ck, {"result": result})
        return result
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"Erreur ga4_get_overview : {e}"


@mcp.tool()
async def ga4_get_traffic_sources(
    property_id: str = "", days: int = 30, limit: int = 20
) -> str:
    """
    Breakdown du trafic GA4 par source/medium :
    sessions, utilisateurs, taux d'engagement, conversions par source.

    Args:
        property_id: ID GA4 (optionnel)
        days: Nombre de jours (défaut 30)
        limit: Nombre de sources (défaut 20)
    """
    try:
        prop = _resolve_ga4_property(property_id)
        client = _get_ga4_client()

        sd, ed = _date_range(days)
        ck = _cache_key("ga4_sources", prop=prop, sd=sd, ed=ed, limit=limit)
        cached = _cache_get(ck)
        if cached:
            return cached["result"]

        request = RunReportRequest(
            property=prop,
            date_ranges=[DateRange(start_date=sd, end_date=ed)],
            dimensions=[
                Dimension(name="sessionSource"),
                Dimension(name="sessionMedium"),
            ],
            metrics=[
                Metric(name="sessions"),
                Metric(name="totalUsers"),
                Metric(name="engagementRate"),
                Metric(name="conversions"),
            ],
            limit=limit,
        )
        response = client.run_report(request)

        if not response.rows:
            return f"Aucune donnée de sources GA4 pour {prop}"

        lines = [
            f"# GA4 Sources de trafic : {prop}",
            f"*{sd} → {ed}*\n",
            "| Source | Medium | Sessions | Users | Engagement | Conv |",
            "|--------|--------|----------|-------|------------|------|",
        ]

        for row in response.rows:
            dims = [d.value for d in row.dimension_values]
            vals = [v.value for v in row.metric_values]
            lines.append(
                f"| {dims[0][:20]} | {dims[1][:15]} | "
                f"{int(float(vals[0])):,} | {int(float(vals[1])):,} | "
                f"{float(vals[2]) * 100:.1f}% | {int(float(vals[3]))} |"
            )

        result = "\n".join(lines)
        _cache_set(ck, {"result": result})
        return result
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"Erreur ga4_get_traffic_sources : {e}"


@mcp.tool()
async def ga4_get_top_pages(
    property_id: str = "", days: int = 30, limit: int = 50
) -> str:
    """
    Top pages GA4 par pageviews avec : vues, utilisateurs, taux d'engagement,
    temps moyen sur page.

    Args:
        property_id: ID GA4 (optionnel)
        days: Nombre de jours (défaut 30)
        limit: Nombre de pages (défaut 50)
    """
    try:
        prop = _resolve_ga4_property(property_id)
        client = _get_ga4_client()

        sd, ed = _date_range(days)
        ck = _cache_key("ga4_top_pages", prop=prop, sd=sd, ed=ed, limit=limit)
        cached = _cache_get(ck)
        if cached:
            return cached["result"]

        request = RunReportRequest(
            property=prop,
            date_ranges=[DateRange(start_date=sd, end_date=ed)],
            dimensions=[Dimension(name="pagePath")],
            metrics=[
                Metric(name="screenPageViews"),
                Metric(name="totalUsers"),
                Metric(name="engagementRate"),
                Metric(name="averageSessionDuration"),
            ],
            limit=limit,
        )
        response = client.run_report(request)

        if not response.rows:
            return f"Aucune donnée de pages GA4 pour {prop}"

        lines = [
            f"# GA4 Top Pages : {prop}",
            f"*{sd} → {ed}*\n",
            "| # | Page | Vues | Users | Engagement | Durée moy |",
            "|---|------|------|-------|------------|-----------|",
        ]

        for i, row in enumerate(response.rows, 1):
            page = row.dimension_values[0].value[:50]
            vals = [v.value for v in row.metric_values]
            lines.append(
                f"| {i} | {page} | {int(float(vals[0])):,} | "
                f"{int(float(vals[1])):,} | {float(vals[2]) * 100:.1f}% | "
                f"{float(vals[3]):.0f}s |"
            )

        result = "\n".join(lines)
        _cache_set(ck, {"result": result})
        return result
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"Erreur ga4_get_top_pages : {e}"


@mcp.tool()
async def ga4_get_landing_pages(
    property_id: str = "", days: int = 30, limit: int = 50
) -> str:
    """
    Landing pages GA4 (première page visitée) :
    sessions entrantes, taux de rebond, conversions initiées.

    Args:
        property_id: ID GA4 (optionnel)
        days: Nombre de jours (défaut 30)
        limit: Nombre de pages (défaut 50)
    """
    try:
        prop = _resolve_ga4_property(property_id)
        client = _get_ga4_client()

        sd, ed = _date_range(days)
        ck = _cache_key("ga4_landing", prop=prop, sd=sd, ed=ed, limit=limit)
        cached = _cache_get(ck)
        if cached:
            return cached["result"]

        request = RunReportRequest(
            property=prop,
            date_ranges=[DateRange(start_date=sd, end_date=ed)],
            dimensions=[Dimension(name="landingPage")],
            metrics=[
                Metric(name="sessions"),
                Metric(name="bounceRate"),
                Metric(name="conversions"),
                Metric(name="totalUsers"),
            ],
            limit=limit,
        )
        response = client.run_report(request)

        if not response.rows:
            return f"Aucune donnée de landing pages GA4 pour {prop}"

        lines = [
            f"# GA4 Landing Pages : {prop}",
            f"*{sd} → {ed}*\n",
            "| # | Landing Page | Sessions | Bounce | Conv | Users |",
            "|---|-------------|----------|--------|------|-------|",
        ]

        for i, row in enumerate(response.rows, 1):
            page = row.dimension_values[0].value[:50]
            vals = [v.value for v in row.metric_values]
            lines.append(
                f"| {i} | {page} | {int(float(vals[0])):,} | "
                f"{float(vals[1]) * 100:.1f}% | {int(float(vals[2]))} | "
                f"{int(float(vals[3])):,} |"
            )

        result = "\n".join(lines)
        _cache_set(ck, {"result": result})
        return result
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"Erreur ga4_get_landing_pages : {e}"


@mcp.tool()
async def ga4_compare_gsc_vs_ga4(
    site_url: str, property_id: str = "", days: int = 30
) -> str:
    """
    Réconciliation GSC vs GA4 :
    - Récupère le trafic organique GA4 (source=google, medium=organic)
    - Récupère les clicks GSC
    - Calcule le ratio clicks_gsc / sessions_ga4 par page
    - Flag les anomalies (ratio < 0.5 ou > 2)

    Args:
        site_url: URL du site GSC
        property_id: ID GA4 (optionnel)
        days: Nombre de jours (défaut 30)
    """
    try:
        prop = _resolve_ga4_property(property_id)

        sd, ed = _date_range(days, end_offset=3)  # lag GSC de 3 jours

        ck = _cache_key("gsc_vs_ga4", site=site_url, prop=prop, sd=sd, ed=ed)
        cached = _cache_get(ck)
        if cached:
            return cached["result"]

        # 1. Données GSC par page
        gsc_service = _get_gsc_service()
        gsc_body = {
            "startDate": sd,
            "endDate": ed,
            "dimensions": ["page"],
            "rowLimit": 500,
            "dataState": DATA_STATE,
        }
        gsc_response = gsc_service.searchanalytics().query(
            siteUrl=site_url, body=gsc_body
        ).execute()

        gsc_pages: dict = {}
        for row in gsc_response.get("rows", []):
            page = row["keys"][0]
            # Normaliser le path
            from urllib.parse import urlparse
            path = urlparse(page).path.rstrip("/") or "/"
            gsc_pages[path] = {
                "clicks": row.get("clicks", 0),
                "impressions": row.get("impressions", 0),
            }

        # 2. Données GA4 trafic organique Google par landing page
        ga4_client = _get_ga4_client()
        ga4_request = RunReportRequest(
            property=prop,
            date_ranges=[DateRange(start_date=sd, end_date=ed)],
            dimensions=[Dimension(name="landingPage")],
            metrics=[
                Metric(name="sessions"),
                Metric(name="totalUsers"),
            ],
            dimension_filter=FilterExpression(
                and_group={
                    "expressions": [
                        FilterExpression(
                            filter=Filter(
                                field_name="sessionSource",
                                string_filter=Filter.StringFilter(
                                    value="google",
                                    match_type=Filter.StringFilter.MatchType.EXACT,
                                ),
                            )
                        ),
                        FilterExpression(
                            filter=Filter(
                                field_name="sessionMedium",
                                string_filter=Filter.StringFilter(
                                    value="organic",
                                    match_type=Filter.StringFilter.MatchType.EXACT,
                                ),
                            )
                        ),
                    ]
                }
            ),
            limit=500,
        )
        ga4_response = ga4_client.run_report(ga4_request)

        ga4_pages: dict = {}
        for row in ga4_response.rows:
            path = row.dimension_values[0].value.rstrip("/") or "/"
            sessions = int(float(row.metric_values[0].value))
            ga4_pages[path] = {"sessions": sessions}

        # 3. Réconciliation
        all_paths = set(gsc_pages.keys()) | set(ga4_pages.keys())

        reconciliation = []
        for path in all_paths:
            gsc_clicks = gsc_pages.get(path, {}).get("clicks", 0)
            ga4_sessions = ga4_pages.get(path, {}).get("sessions", 0)

            if ga4_sessions > 0:
                ratio = gsc_clicks / ga4_sessions
            elif gsc_clicks > 0:
                ratio = float("inf")
            else:
                continue  # Pas de données des deux côtés

            # Ne garder que les pages avec un minimum de données
            if gsc_clicks < 5 and ga4_sessions < 5:
                continue

            anomaly = ""
            if ratio < 0.5:
                anomaly = "GSC sous-rapporte ou GA4 sur-rapporte"
            elif ratio > 2.0:
                anomaly = "GSC sur-rapporte ou GA4 sous-rapporte (tracking?)"
            elif ratio == float("inf"):
                anomaly = "Pas de sessions GA4 — tracking manquant?"

            reconciliation.append({
                "path": path,
                "gsc_clicks": gsc_clicks,
                "ga4_sessions": ga4_sessions,
                "ratio": ratio,
                "anomaly": anomaly,
            })

        reconciliation.sort(
            key=lambda x: abs(x["ratio"] - 1) if x["ratio"] != float("inf") else 999,
            reverse=True,
        )

        lines = [
            f"# Réconciliation GSC vs GA4",
            f"**Site :** {site_url} | **GA4 :** {prop}",
            f"*{sd} → {ed}*\n",
            f"Pages analysées : {len(reconciliation)}\n",
        ]

        # Totaux
        total_gsc = sum(r["gsc_clicks"] for r in reconciliation)
        total_ga4 = sum(r["ga4_sessions"] for r in reconciliation)
        global_ratio = total_gsc / total_ga4 if total_ga4 else 0

        lines.extend([
            "## Totaux",
            f"| Métrique | Valeur |",
            f"|----------|--------|",
            f"| Clicks GSC | {total_gsc:,} |",
            f"| Sessions GA4 (organic google) | {total_ga4:,} |",
            f"| Ratio global | {global_ratio:.2f} |",
            "",
        ])

        # Anomalies
        anomalies = [r for r in reconciliation if r["anomaly"]]
        if anomalies:
            lines.append(f"## Anomalies ({len(anomalies)} pages)\n")
            lines.append("| Page | GSC Clicks | GA4 Sessions | Ratio | Diagnostic |")
            lines.append("|------|-----------|-------------|-------|------------|")
            for r in anomalies[:30]:
                ratio_str = f"{r['ratio']:.2f}" if r["ratio"] != float("inf") else "∞"
                lines.append(
                    f"| {r['path'][:40]} | {r['gsc_clicks']} | "
                    f"{r['ga4_sessions']} | {ratio_str} | {r['anomaly']} |"
                )
        else:
            lines.append("Aucune anomalie détectée — les données sont cohérentes.")

        result = "\n".join(lines)
        _cache_set(ck, {"result": result})
        return result
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"Erreur ga4_compare_gsc_vs_ga4 : {e}"


# =============================================================================
# MAIN
# =============================================================================

if __name__ == "__main__":
    mcp.run(transport="stdio")
