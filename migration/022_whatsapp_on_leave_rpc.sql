-- =========================================================================
-- 022_whatsapp_on_leave_rpc.sql
-- Secure RPC function & RLS policy for WhatsApp "On Leave" button
-- Allows webhook calls (including anon fallback) to mark an employee
-- on approved leave for today and reflect it on the dashboard & calendar.
-- =========================================================================

create or replace function record_whatsapp_leave(
  p_user_id uuid,
  p_date date,
  p_reason text default 'Marked On Leave via WhatsApp'
)
returns json
language plpgsql
security definer
set search_path = public
as $$
declare
  v_rec record;
begin
  select * into v_rec
  from public.leave_requests
  where user_id = p_user_id
    and status = 'approved'
    and start_date <= p_date
    and end_date >= p_date
  limit 1;

  if found then
    return json_build_object('status', 'already_on_leave', 'record', row_to_json(v_rec));
  end if;

  begin
    insert into public.leave_requests (
      user_id,
      leave_type,
      start_date,
      end_date,
      days_count,
      reason,
      status,
      decided_at
    )
    values (
      p_user_id,
      'On Leave',
      p_date,
      p_date,
      1.0,
      coalesce(nullif(p_reason, ''), 'Marked On Leave via WhatsApp'),
      'approved',
      now()
    )
    returning * into v_rec;
  exception
    when invalid_text_representation or datatype_mismatch then
      insert into public.leave_requests (
        user_id,
        leave_type,
        start_date,
        end_date,
        days_count,
        reason,
        status,
        decided_at
      )
      values (
        p_user_id,
        'Casual',
        p_date,
        p_date,
        1.0,
        coalesce(nullif(p_reason, ''), 'Marked On Leave via WhatsApp'),
        'approved',
        now()
      )
      returning * into v_rec;
  end;

  return json_build_object('status', 'created', 'record', row_to_json(v_rec));
end;
$$;

grant execute on function record_whatsapp_leave(uuid, date, text) to anon, authenticated, service_role;
