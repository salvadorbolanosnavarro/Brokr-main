-- Migración: marcar como NO entregados los mensajes de Recepción que nunca
-- salieron. Correr una vez en el SQL Editor de Supabase. Solo toca mensajes
-- que Meta rechazó (no tienen número de confirmación de Meta) y que hoy la
-- bandeja muestra como si se hubieran enviado.

-- 1) Los que fallaron porque el número ya había perdido su conexión con Meta.
UPDATE wa2_mensajes m
   SET status = 'fallido',
       entrega_error = 'Este número perdió la conexión con Meta. Ve a WhatsApp → Números y vuelve a conectarlo.'
  FROM wa2_conversaciones c
  JOIN wa2_numeros n ON n.id = c.numero_id
 WHERE c.id = m.conversacion_id
   AND m.direction = 'out' AND m.sender IN ('ia', 'agente')
   AND m.wa_message_id IS NULL AND m.entrega_error IS NULL
   AND n.token_error_at IS NOT NULL
   AND m.created_at >= n.token_error_at - interval '1 minute';

-- 2) Cualquier otro que tampoco salió (razón exacta desconocida).
UPDATE wa2_mensajes
   SET status = 'fallido',
       entrega_error = 'WhatsApp no aceptó este mensaje: el cliente no lo recibió.'
 WHERE direction = 'out' AND sender IN ('ia', 'agente')
   AND wa_message_id IS NULL AND entrega_error IS NULL;

-- Resumen (solo lectura): cuántos quedaron marcados como no entregados.
SELECT entrega_error, count(*) AS mensajes
  FROM wa2_mensajes
 WHERE status = 'fallido'
 GROUP BY entrega_error;
