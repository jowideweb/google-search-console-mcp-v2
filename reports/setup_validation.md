# Rapport de validation MCP GSC + GA4

Date : 2026-03-12

## Structure du projet

```
google-search-console-mcp-v2/
├── server/
│   └── gsc_server.py          # Serveur MCP principal (stdio, service account)
├── credentials/
│   └── .gitkeep               # Dossier pour service_account.json
├── cache/
│   └── .gitkeep               # Cache SQLite local
├── reports/
│   └── .gitkeep               # Rapports générés
├── .mcp.json                   # Config Claude Code
├── CLAUDE.md                   # Instructions pour Claude Code
├── .env.example                # Template des variables d'env
├── .gitignore                  # Strict (credentials, cache, .env exclus)
├── requirements.txt            # Dépendances Python
├── README.md                   # Documentation (v2 remote originale)
├── gsc_server_remote.py        # Ancien serveur v2 remote (conservé)
├── Dockerfile                  # Config Docker v2 remote (conservé)
├── Procfile                    # Config Railway v2 remote (conservé)
└── railway.toml                # Config Railway v2 remote (conservé)
```

## TEST 1 : Chargement du serveur MCP

- **Statut** : OK
- **Module** : `server/gsc_server.py` se charge sans erreur
- **Outils détectés** : 20
  - GSC (14) : list_properties, get_search_analytics, get_performance_overview, find_keyword_opportunities, get_top_pages, get_device_comparison, get_country_breakdown, inspect_url, get_sitemaps, submit_sitemap, request_indexing, export_analytics, detect_cannibalization, cache_status, invalidate_cache
  - GA4 (5) : ga4_get_overview, ga4_get_traffic_sources, ga4_get_top_pages, ga4_get_landing_pages, ga4_compare_gsc_vs_ga4
  - Cache (1) : invalidate_cache (comptée avec GSC ci-dessus)

## TEST 2-3 : Connexion API GSC

- **Statut** : Non testable dans cet environnement
- **Raison** : Pas de fichier `credentials/service_account.json` disponible
- **Action requise** : Placer le service account JSON dans `./credentials/service_account.json`

## TEST 4 : Cache

- **Statut** : OK (infrastructure)
- **Base SQLite** : `cache/gsc_cache.db` créée automatiquement au chargement
- **TTL configuré** : 6 heures (modifiable via `GSC_CACHE_TTL_HOURS`)
- **Test fonctionnel** : Non testable sans credentials

## TEST 5 : Nouveaux outils

- `detect_cannibalization` : Implementé
- `cache_status` : Implementé
- `invalidate_cache` : Implementé

## TEST 6 : GA4

- **Statut** : Non testable (GA4_PROPERTY_ID non configuré)
- **5 outils GA4** : Implementés et chargés
- **Action requise** : Définir `GA4_PROPERTY_ID` dans `.env`

## Résumé

| Test | Statut | Note |
|------|--------|------|
| Chargement module | OK | 20 outils chargés |
| Syntaxe Python | OK | Pas d'erreur |
| Cache SQLite | OK | DB créée automatiquement |
| .mcp.json | OK | Config Claude Code prête |
| CLAUDE.md | OK | Documentation complète |
| .gitignore | OK | Credentials/cache exclus |
| Connexion GSC | Action requise | Placer service_account.json |
| Connexion GA4 | Action requise | Configurer GA4_PROPERTY_ID |

## Actions manuelles requises

1. **Service account Google** : Placer `service_account.json` dans `./credentials/`
2. **Droits GSC** : Ajouter l'email du service account dans Search Console > Settings > Users and permissions (permission "Full" ou "Restricted")
3. **Droits GA4** : Ajouter l'email du service account dans GA4 > Admin > Property Access Management (role "Viewer")
4. **Variable GA4** : Définir `GA4_PROPERTY_ID` dans un fichier `.env` à la racine
5. **Installer les dépendances** : `pip install -r requirements.txt` (ou `uv pip install -r requirements.txt`)

## Prochaines étapes recommandées

1. Compléter la configuration (service account + droits)
2. Tester `list_properties` pour vérifier l'accès GSC
3. Tester `ga4_get_overview` pour vérifier l'accès GA4
4. Lancer les recettes du CLAUDE.md pour valider l'ensemble
