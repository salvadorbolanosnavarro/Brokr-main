// Durante la convivencia con gruponavarro.mx todo el sitio es noindex (X-Robots-Tag + meta).
// Se permite rastrear para que los buscadores lean el noindex; no se anuncia el sitemap.
export const GET = () => new Response(
  process.env.PUBLIC_INDEXING === 'true'
    ? `User-agent: *\nDisallow: /admin\nDisallow: /api/\nSitemap: ${(process.env.PUBLIC_SITE_URL || '').replace(/\/$/, '')}/sitemap.xml\n`
    : `# Sitio en convivencia: no indexar.\nUser-agent: *\nDisallow: /admin\nDisallow: /api/\n`,
  { headers: { 'Content-Type': 'text/plain; charset=utf-8' } });
