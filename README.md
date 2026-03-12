# GSC + GA4 MCP Server — Local Edition

Serveur MCP local qui connecte **Google Search Console** et **Google Analytics 4** a Claude Code.
Tout tourne en local via stdio. Aucune donnee ne sort vers un service tiers.

## Quick Start

### 1. Creer un service account Google

1. Aller sur [Google Cloud Console](https://console.cloud.google.com/)
2. Creer un projet (ou selectionner un existant)
3. Activer les APIs :
   - [Search Console API](https://console.cloud.google.com/apis/library/searchconsole.googleapis.com)
   - [Google Analytics Data API](https://console.cloud.google.com/apis/library/analyticsdata.googleapis.com)
   - [Indexing API](https://console.cloud.google.com/apis/library/indexing.googleapis.com) (optionnel)
4. Aller dans **Credentials** > **Create Credentials** > **Service Account**
5. Telecharger le fichier JSON et le placer dans `./credentials/service_account.json`

### 2. Donner les droits au service account

**GSC :**
- Search Console > Propriete > Settings > Users and permissions
- Ajouter l'email du service account (format : `xxx@projet.iam.gserviceaccount.com`)
- Permission : "Full" ou "Restricted"

**GA4 :**
- Google Analytics > Admin > Property Access Management
- Ajouter l'email du service account
- Role : "Viewer"

### 3. Configurer

```bash
# Copier le template (deja fait si vous avez clone le repo)
cp .env.example .env

# Editer .env avec votre GA4 property ID
# GA4_PROPERTY_ID=123456789
```

### 4. Installer les dependances

```bash
pip install -r requirements.txt
```

### 5. Utiliser avec Claude Code

Le fichier `.mcp.json` est deja configure. Claude Code detectera automatiquement le serveur MCP.

```bash
# Verifier que le MCP est detecte
claude mcp list
```

## Outils disponibles (20)

### GSC (14 outils)

| Outil | Description |
|-------|-------------|
| `list_properties` | Liste les proprietes GSC accessibles |
| `get_search_analytics` | Donnees de recherche (clicks, impressions, CTR, position) |
| `get_performance_overview` | Vue d'ensemble des performances |
| `find_keyword_opportunities` | Quick wins SEO |
| `get_top_pages` | Top pages par clicks |
| `get_device_comparison` | Mobile vs desktop vs tablet |
| `get_country_breakdown` | Trafic par pays |
| `inspect_url` | Statut d'indexation d'une URL |
| `get_sitemaps` | Liste des sitemaps |
| `submit_sitemap` | Soumettre un sitemap |
| `request_indexing` | Demander l'indexation d'une URL |
| `export_analytics` | Export CSV/JSON |
| `detect_cannibalization` | Detection de cannibalisation de mots-cles |
| `cache_status` / `invalidate_cache` | Gestion du cache local |

### GA4 (5 outils)

| Outil | Description |
|-------|-------------|
| `ga4_get_overview` | Sessions, users, pageviews, bounce rate, conversions |
| `ga4_get_traffic_sources` | Breakdown source/medium |
| `ga4_get_top_pages` | Top pages par vues |
| `ga4_get_landing_pages` | Landing pages avec bounce et conversions |
| `ga4_compare_gsc_vs_ga4` | Reconciliation clicks GSC vs sessions GA4 |

## Structure du projet

```
google-search-console-mcp-v2/
├── server/
│   └── gsc_server.py          # Serveur MCP (stdio, service account)
├── credentials/
│   └── service_account.json   # Votre fichier de credentials (gitignored)
├── cache/
│   └── gsc_cache.db           # Cache SQLite local (gitignored)
├── reports/                   # Rapports generes
├── .mcp.json                  # Config Claude Code
├── CLAUDE.md                  # Instructions pour Claude Code
├── .env                       # Variables d'environnement (gitignored)
├── .env.example               # Template
├── .gitignore                 # Strict
├── requirements.txt           # Dependances Python
└── README.md                  # Ce fichier
```

## Variables d'environnement

| Variable | Defaut | Description |
|----------|--------|-------------|
| `GSC_CREDENTIALS_PATH` | `./credentials/service_account.json` | Chemin vers le service account |
| `GSC_DATA_STATE` | `all` | `all` = donnees fraiches, `final` = confirmees |
| `GSC_CACHE_TTL_HOURS` | `6` | TTL du cache (0 = desactive) |
| `GSC_MAX_ROWS` | `25000` | Max lignes par requete |
| `GA4_PROPERTY_ID` | *(vide)* | ID numerique de la propriete GA4 |

## Licence

MIT
