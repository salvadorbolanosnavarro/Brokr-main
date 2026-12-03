-- Migración: guardar si cada número de WhatsApp está en coexistencia.
-- Correr manualmente en el SQL Editor de Supabase. Es aditiva: no borra nada.
--
-- coexistencia:
--   true  = el número vive en el celular del asesor Y en Broquer. Lo que llega
--           a la bandeja también lo ve en su app de WhatsApp Business.
--   false = se conectó solo a la Cloud API: el número ya no funciona en la app
--           del celular, así que los mensajes solo se ven en Broquer.
--   null  = no se sabe todavía (números conectados antes de este cambio).
--           En cuanto Meta mande algo que solo existe en coexistencia (lo que
--           el asesor escribe desde su celular, su agenda o su historial),
--           Broquer lo marca en true solo.

ALTER TABLE wa2_numeros ADD COLUMN IF NOT EXISTS coexistencia boolean;

-- Relleno de los números que ya están conectados: si Broquer ya recibió la
-- agenda, el historial o algún mensaje escrito desde el celular, ese número
-- está en coexistencia (wa2_agenda solo se llena con esos eventos).
UPDATE wa2_numeros n
   SET coexistencia = true
 WHERE n.coexistencia IS NULL
   AND EXISTS (SELECT 1 FROM wa2_agenda a WHERE a.numero_id = n.id);

-- Resumen (solo lectura): cuántos números quedaron en cada estado.
SELECT coexistencia, count(*) AS numeros
  FROM wa2_numeros
 GROUP BY coexistencia
 ORDER BY coexistencia NULLS LAST;
