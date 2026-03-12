## 1. Description du projet

Ce MCP connecte **Google Search Console** et **Google Analytics 4** à Claude Code.
Tout tourne localement via transport **stdio**. Aucune donnée ne sort vers un service tiers.
Auth par **service account Google** — pas d'OAuth interactif.

## 2. Configuration requise

### Variables d'environnement

| Variable | Défaut | Description |
|----------|--------|-------------|
| `GSC_CREDENTIALS_PATH` | `./credentials/service_account.json` | Chemin vers le fichier service account |
| `GSC_SKIP_OAUTH` | `true` | Toujours `true` (pas d'OAuth interactif) |
| `GSC_DATA_STATE` | `all` | `all` = données fraîches, `final` = confirmées (lag 2-3j) |
| `GSC_CACHE_TTL_HOURS` | `6` | TTL du cache en heures (0 = désactivé) |
| `GSC_MAX_ROWS` | `25000` | Max rows par requête GSC (max API = 25000) |
| `GA4_PROPERTY_ID` | *(vide)* | ID numérique de la propriété GA4 |

### Format des site_url GSC

Deux formats valides :
- **Domain property** : `sc-domain:botmind.io` (couvre tous les sous-domaines et protocoles)
- **URL prefix** : `https://botmind.io/` (attention au slash final obligatoire)

Utiliser `list_properties` pour voir les propriétés accessibles et leur format exact.

### Trouver son GA4 property_id

1. Ouvrir Google Analytics 4
2. Aller dans **Admin** (roue dentée en bas à gauche)
3. **Property Settings** → l'ID numérique est affiché en haut (ex: `123456789`)
4. Ajouter le service account comme **Lecteur** dans Admin > Property Access Management

## 3. Outils GSC disponibles

| Outil | Paramètres | Retourne | Exemple |
|-------|-----------|----------|---------|
| `list_properties` | *(aucun)* | Liste des propriétés GSC accessibles | "Liste mes propriétés GSC" |
| `get_search_analytics` | `site_url`, `days=28`, `start_date`, `end_date`, `dimensions=query`, `row_limit=25`, `search_type=web` | Tableau clicks/impr/CTR/pos par dimension | "Montre les top queries de botmind.io sur 30 jours" |
| `get_performance_overview` | `site_url`, `days=28` | Totaux clicks, impressions, CTR, position | "Performance overview de botmind.io" |
| `find_keyword_opportunities` | `site_url`, `days=28`, `min_impressions=100`, `max_position=20`, `min_position=4` | Quick wins SEO triés par potentiel | "Trouve les quick wins sur botmind.io, 90 jours" |
| `get_top_pages` | `site_url`, `days=28`, `limit=20` | Top pages par clicks | "Top 50 pages de botmind.io" |
| `get_device_comparison` | `site_url`, `days=28` | Répartition mobile/desktop/tablet | "Compare mobile vs desktop sur botmind.io" |
| `get_country_breakdown` | `site_url`, `days=28`, `limit=15` | Trafic par pays | "Répartition pays de botmind.io" |
| `inspect_url` | `site_url`, `page_url` | Statut d'indexation, crawl, canonical | "Inspecte l'indexation de botmind.io/pricing" |
| `get_sitemaps` | `site_url` | Liste des sitemaps et leur statut | "Sitemaps de botmind.io" |
| `submit_sitemap` | `site_url`, `sitemap_url` | Confirmation de soumission | "Soumets le sitemap botmind.io/sitemap.xml" |
| `request_indexing` | `url` | Confirmation (JobPosting/BroadcastEvent surtout) | "Demande l'indexation de botmind.io/blog/nouveau" |
| `export_analytics` | `site_url`, `days=28`, `dimensions=query`, `format=csv`, `row_limit=500` | Données en CSV ou JSON | "Exporte les données GSC en JSON, 90 jours" |
| `detect_cannibalization` | `site_url`, `days=90`, `limit=200` | Queries avec 2+ pages + recommandations | "Analyse la cannibalisation sur botmind.io" |
| `cache_status` | *(aucun)* | État du cache (entrées, TTL, taille) | "Statut du cache" |
| `invalidate_cache` | *(aucun)* | Confirmation de vidage | "Vide le cache" |

## 4. Outils GA4 disponibles

| Outil | Paramètres | Retourne | Exemple |
|-------|-----------|----------|---------|
| `ga4_get_overview` | `property_id`, `days=30` | Sessions, users, pageviews, bounce rate, durée, conversions | "Overview GA4 sur 30 jours" |
| `ga4_get_traffic_sources` | `property_id`, `days=30`, `limit=20` | Breakdown source/medium avec sessions, engagement, conversions | "Sources de trafic GA4" |
| `ga4_get_top_pages` | `property_id`, `days=30`, `limit=50` | Top pages par vues avec engagement et durée | "Top pages GA4 sur 30 jours" |
| `ga4_get_landing_pages` | `property_id`, `days=30`, `limit=50` | Landing pages avec sessions, bounce, conversions | "Landing pages GA4" |
| `ga4_compare_gsc_vs_ga4` | `site_url`, `property_id`, `days=30` | Réconciliation clicks GSC vs sessions GA4 organic, anomalies flaggées | "Compare GSC vs GA4 sur botmind.io" |

## 5. Formats de dates

- Toujours utiliser le format **YYYY-MM-DD**
- **Lag GSC** : les données des 3 derniers jours sont incomplètes
- Pour des données fiables, utiliser `end_date = aujourd'hui - 3 jours`
- `GSC_DATA_STATE=all` donne les données fraîches (comme le dashboard GSC)
- `GSC_DATA_STATE=final` donne uniquement les données confirmées

## 6. Limitations connues

- **GSC** : délai de 2-3 jours sur les données récentes — les chiffres des 3 derniers jours peuvent changer
- **GSC** : les propriétés `sc-domain:` nécessitent des permissions spéciales (le service account doit être ajouté comme utilisateur dans Search Console)
- **GA4** : sampling possible sur les longues périodes (>90 jours) — les chiffres peuvent être approximatifs
- **GA4** : certaines métriques (scroll depth) ne sont disponibles que si les événements améliorés sont activés
- **Cache** : invalidation manuelle via `invalidate_cache()` si les données semblent incohérentes
- **Indexing API** : fonctionne principalement pour les pages JobPosting et BroadcastEvent

## 7. Recettes pretes a l'emploi

### RECETTE A — Audit rapide hebdomadaire
```
Lance un audit GSC complet sur [SITE] pour les 7 derniers jours.
Compare avec la semaine précédente. Identifie les variations > 20%.
```

### RECETTE B — Quick wins
```
Trouve tous les quick wins SEO sur [SITE] : pages entre position 4 et 20,
min 100 impressions sur 90 jours. Classe par potentiel décroissant.
```

### RECETTE C — Réconciliation GSC/GA4
```
Lance ga4_compare_gsc_vs_ga4 sur [SITE] / property [GA4_ID] pour les
30 derniers jours. Explique les anomalies détectées.
```

### RECETTE D — Cannibalisation
```
Analyse la cannibalisation sur [SITE] sur 90 jours, top 200 queries.
Pour chaque cas, donne une recommandation concrète.
```

### RECETTE E — Rapport mensuel
```
Génère un rapport mensuel complet sur [SITE] : GSC + GA4, 30 jours vs 30 jours
précédents. Sauvegarde dans ./reports/monthly_YYYYMM.md
```

### RECETTE F — Diagnostic post-update Google
```
Sur [SITE], compare les 30 jours avant et après [DATE_UPDATE].
Identifie les pages et queries les plus impactées.
```

## 8. Dépannage

| Erreur | Cause | Solution |
|--------|-------|----------|
| **403 Forbidden** | Le service account n'a pas accès à la propriété | Ajouter le service account dans Search Console > Settings > Users and permissions |
| **404 Not Found** | Format de `site_url` incorrect | Utiliser `list_properties` pour voir le format exact |
| **Credentials introuvables** | Chemin `GSC_CREDENTIALS_PATH` incorrect | Vérifier que `./credentials/service_account.json` existe |
| **Cache stale** | Données obsolètes en cache | Lancer `invalidate_cache()` |
| **Données GA4 manquantes** | `GA4_PROPERTY_ID` non configuré | Définir la variable dans `.env` ou passer `property_id` en paramètre |
| **GA4 Permission Denied** | Service account pas ajouté comme lecteur GA4 | Admin > Property Access Management > Ajouter le service account |
