# Result database migrations

Chain: 34d1aec7bf86 -> add_result_rulebook_tables -> add_rulebook_pass_filters
-> add_exam_show_pass_fail -> add_task_delegations -> add_scheme_subject_groups

Rules:
- Revision ids are at most 32 characters.
- Keep one Alembic head. Run alembic heads before and after creating a migration.
- Never change the structure by hand. Use an Alembic file.
- Run alembic upgrade head only after every developer has the new migration files.
- Deploy does not run migrations: run alembic upgrade head by hand on production.
