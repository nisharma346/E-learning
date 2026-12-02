from django.db import migrations


def fix_admin_log_user_foreign_key(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != 'sqlite':
        raise RuntimeError(
            'This migration repairs the SQLite admin log schema; '
            f'unsupported database vendor: {connection.vendor}.'
        )

    log_entry_model = apps.get_model('admin', 'LogEntry')
    user_field = log_entry_model._meta.get_field('user')
    user_table = user_field.remote_field.model._meta.db_table
    log_table = log_entry_model._meta.db_table
    quote = connection.ops.quote_name

    with connection.cursor() as cursor:
        foreign_keys = cursor.execute(
            f'PRAGMA foreign_key_list({quote(log_table)})'
        ).fetchall()
        user_foreign_key = next(
            (fk for fk in foreign_keys if fk[3] == user_field.column),
            None,
        )

        if user_foreign_key is None:
            raise RuntimeError(
                f'{log_table}.{user_field.column} has no foreign-key constraint.'
            )
        if user_foreign_key[2] == user_table:
            return
        if user_foreign_key[2] != 'auth_user':
            raise RuntimeError(
                f'{log_table}.{user_field.column} references unexpected table '
                f'{user_foreign_key[2]!r}; expected {user_table!r}.'
            )

        orphaned_user_ids = cursor.execute(
            f'SELECT DISTINCT log.{quote(user_field.column)} '
            f'FROM {quote(log_table)} AS log '
            f'LEFT JOIN {quote(user_table)} AS users '
            f'ON users.{quote(user_field.target_field.column)} = '
            f'log.{quote(user_field.column)} '
            f'WHERE users.{quote(user_field.target_field.column)} IS NULL'
        ).fetchall()
        if orphaned_user_ids:
            ids = [row[0] for row in orphaned_user_ids]
            raise RuntimeError(
                'Cannot repair the admin log user foreign key without '
                f'orphaning existing log entries. Missing custom user IDs: {ids}.'
            )

    legacy_user_field = user_field.clone()
    legacy_user_field.remote_field.model = apps.get_model('auth', 'User')
    legacy_user_field.model = log_entry_model
    legacy_user_field.set_attributes_from_name(user_field.name)
    schema_editor.alter_field(
        log_entry_model,
        legacy_user_field,
        user_field,
        strict=True,
    )


class Migration(migrations.Migration):

    dependencies = [
        ('admin', '0003_logentry_add_action_flag_choices'),
        ('skill_global', '0019_contactmessage'),
    ]

    operations = [
        migrations.RunPython(
            fix_admin_log_user_foreign_key,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
