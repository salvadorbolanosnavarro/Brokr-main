import { allRoutes } from '../lib/routes.ts';
const origin = (process.env.PUBLIC_SITE_URL || 'https://navarro-morelia.pages.dev').replace(/\/$/, '');
export const GET = () => {
  const urls = allRoutes().filter(r => r.index).map(r => {
    const es = origin + r.path, en = origin + (r.path === '/' ? '/en/' : '/en' + r.path);
    return `<url><loc>${es}</loc><xhtml:link rel="alternate" hreflang="es-MX" href="${es}"/><xhtml:link rel="alternate" hreflang="en" href="${en}"/></url><url><loc>${en}</loc><xhtml:link rel="alternate" hreflang="es-MX" href="${es}"/><xhtml:link rel="alternate" hreflang="en" href="${en}"/></url>`;
  }).join('');
  return new Response(`<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">${urls}</urlset>`, { headers: { 'Content-Type': 'application/xml; charset=utf-8' } });
};
