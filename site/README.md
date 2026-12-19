# Landing page

Static page served at <https://prune-agents.vercel.app>. No build step.

The Vercel project `prune-agents` is connected to this GitHub repository with
Root Directory `site`. Every push to `main` deploys to production, and other
branches get preview URLs.

Preview locally:

```bash
python -m http.server 4173 --directory site
```
