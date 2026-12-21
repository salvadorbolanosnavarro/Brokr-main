// Índice público para búsqueda en el navegador: solo campos públicos, celda aproximada.
import { LISTINGS, toPublic } from '../../lib/data.ts';
export const GET = () => new Response(JSON.stringify(LISTINGS.map(toPublic)), { headers: { 'Content-Type': 'application/json; charset=utf-8' } });
