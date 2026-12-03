"""API, MCP y app de Zapier de Cecil.

Todo vive aquí, separado de la app de Broquer. Una llave de Cecil actúa como su
dueño: cada lectura y escritura pasa por las mismas reglas de la base (RLS) y
los mismos endpoints que usa la app, así que una llave nunca ve más de lo que
su dueño ve en Cecil (permisos de empresa incluidos). Ver CECIL_API.md.
"""
