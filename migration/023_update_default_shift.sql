-- =========================================================================
-- 023_update_default_shift.sql
-- Update default General Shift to 09:30 AM - 06:30 PM with 30 min tolerance
-- =========================================================================

update public.attendance_shifts
set start_time = '09:30:00',
    end_time = '18:30:00',
    grace_minutes = 30
where is_default = true or name = 'General';

insert into public.attendance_shifts (name, start_time, end_time, grace_minutes, is_default)
select 'General', '09:30:00', '18:30:00', 30, true
where not exists (
  select 1 from public.attendance_shifts where is_default = true or name = 'General'
);
