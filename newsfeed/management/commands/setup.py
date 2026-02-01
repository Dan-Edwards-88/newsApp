"""Interactive project bootstrap utility for this News app.

Writes a .env file with DB configuration (SQLite or MySQL), generates a
SECRET_KEY if missing, can write production security flags, and can optionally
create an admin. After writing .env, it runs ``makemigrations``/``migrate`` and
seeds roles/permissions by spawning ``manage.py`` in a new process so the new
env loads.

Examples::

    python manage.py bootstrap --non-interactive
    python manage.py bootstrap --db mysql --db-host 127.0.0.1 --db-port 3306 \
        --db-name newsdb --db-user root --db-password secret --non-interactive
    python manage.py bootstrap --create-admin --admin-username admin \
        --admin-email admin@example.com --admin-password Pass123 --non-interactive
    python manage.py bootstrap --prod --allowed-hosts example.com,www.example.com \
        --csrf-trusted-origins https://example.com,https://www.example.com \
        --site-url https://example.com
"""

from __future__ import annotations

import os
import sys
import shutil
import getpass
import subprocess
from pathlib import Path
from typing import Dict, Optional
from django.core.management.base import BaseCommand
from django.conf import settings
from django.contrib.auth import get_user_model


# --- .env helpers ---
def _read_env(path: Path) -> Dict[str, str]:
    """Read a .env file into a key/value mapping.

    :param path: Path to the .env file.
    :type path: Path
    :return: Parsed environment variables.
    :rtype: dict[str, str]
    """
    data: Dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            data[k.strip()] = v
    return data


def _write_env(path: Path, mapping: Dict[str, str]) -> None:
    """Write a mapping of env values to a .env file.

    :param path: Path to the .env file.
    :type path: Path
    :param mapping: Key/value pairs to write (overrides existing keys).
    :type mapping: dict[str, str]
    :return: None
    :rtype: None
    """
    existing = _read_env(path)
    existing.update({k: v for k, v in mapping.items() if v is not None})
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        for k in sorted(existing.keys()):
            f.write(f"{k}={existing[k]}\n")
    shutil.move(tmp, path)


def _prompt(msg: str, default: Optional[str] = None, secret: bool = False) -> str:
    """Prompt for a value with optional default and secret input.

    :param msg: Prompt label.
    :type msg: str
    :param default: Default value if the user submits empty input.
    :type default: str | None
    :param secret: Whether to hide input while typing.
    :type secret: bool
    :return: The entered (or defaulted) value.
    :rtype: str
    """
    label = f"{msg}{f' [{default}]' if default else ''}: "
    if secret:
        val = getpass.getpass(label)
    else:
        val = input(label).strip()
    return val or (default or "")


def _csv(s: str) -> str:
    """Normalize a comma-separated list by trimming items.

    :param s: Raw comma-separated string.
    :type s: str
    :return: Normalized comma-separated string.
    :rtype: str
    """
    parts = [p.strip() for p in s.split(",") if p.strip()]
    return ",".join(parts)


def _create_mysql_db_if_needed(
    host: str, port: str, name: str, user: str, password: str
) -> bool:
    """Create the MySQL database if it doesn't exist.

    :param host: Database host.
    :type host: str
    :param port: Database port.
    :type port: str
    :param name: Database name.
    :type name: str
    :param user: Database user.
    :type user: str
    :param password: Database password.
    :type password: str
    :return: ``True`` if created; ``False`` if it already existed.
    :rtype: bool
    :raises RuntimeError: If a connection failure occurs.
    """
    try:
        try:
            import pymysql as mysql  # type: ignore

            # Connect without specifying a database
            conn = mysql.connect(
                host=host,
                port=int(port),
                user=user,
                passwd=password,
                connect_timeout=5,
            )
            cur = conn.cursor()
            # Check if database exists
            cur.execute("SHOW DATABASES LIKE %s", (name,))
            exists = cur.fetchone() is not None
            if not exists:
                # Create the database with utf8mb4 charset
                cur.execute(
                    f"CREATE DATABASE `{name}` "
                    f"CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                )
                conn.commit()
            cur.close()
            conn.close()
            return not exists
        except ImportError:
            import MySQLdb  # type: ignore

            # Connect without specifying a database
            conn = MySQLdb.connect(
                host=host,
                port=int(port),
                user=user,
                passwd=password,
                connect_timeout=5,
            )
            cur = conn.cursor()
            # Check if database exists
            cur.execute("SHOW DATABASES LIKE %s", (name,))
            exists = cur.fetchone() is not None
            if not exists:
                # Create the database with utf8mb4 charset
                cur.execute(
                    f"CREATE DATABASE `{name}` "
                    f"CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                )
                conn.commit()
            cur.close()
            conn.close()
            return not exists
    except Exception as e:
        raise RuntimeError(f"MySQL/MariaDB connection failed: {e}")


def _test_mysql(host: str, port: str, name: str, user: str, password: str) -> None:
    """Test a MySQL/MariaDB connection.

    :param host: Database host.
    :type host: str
    :param port: Database port.
    :type port: str
    :param name: Database name.
    :type name: str
    :param user: Database user.
    :type user: str
    :param password: Database password.
    :type password: str
    :return: None
    :rtype: None
    :raises RuntimeError: If a connection failure occurs.
    """
    try:
        try:
            import pymysql as mysql  # type: ignore

            conn = mysql.connect(
                host=host,
                port=int(port),
                db=name,
                user=user,
                passwd=password,
                connect_timeout=5,
            )
            cur = conn.cursor()
            cur.execute("SELECT 1;")
            cur.fetchone()
            cur.close()
            conn.close()
            return
        except ImportError:
            import MySQLdb  # type: ignore

            conn = MySQLdb.connect(
                host=host,
                port=int(port),
                db=name,
                user=user,
                passwd=password,
                connect_timeout=5,
            )
            cur = conn.cursor()
            cur.execute("SELECT 1;")
            cur.fetchone()
            cur.close()
            conn.close()
            return
    except Exception as e:
        raise RuntimeError(f"MySQL/MariaDB connection failed: {e}")


def _run_manage(args: list[str], project_root: Path, extra_env: Optional[Dict[str, str]] = None) -> None:
    """Run manage.py with the given arguments in a subprocess.

    :param args: Arguments to pass to manage.py.
    :type args: list[str]
    :param project_root: Project root containing manage.py.
    :type project_root: Path
    :param extra_env: Extra environment variables to set.
    :type extra_env: dict[str, str] | None
    :return: None
    :rtype: None
    :raises SystemExit: When the subprocess returns a non-zero exit code.
    """
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    cmd = [sys.executable, str(project_root / "manage.py"), *args]
    proc = subprocess.run(cmd, cwd=str(project_root), env=env)
    if proc.returncode != 0:
        raise SystemExit(proc.returncode)


class Command(BaseCommand):
    help = "Interactive first-run setup: write .env (DB + security), migrate, optional admin, and seed roles."

    def add_arguments(self, parser):
        parser.add_argument("--non-interactive", action="store_true", help="No prompts; use flags/defaults.")
        parser.add_argument("--db", choices=["mysql", "sqlite"], help="Database engine.")
        # MySQL flags
        parser.add_argument("--db-host")
        parser.add_argument("--db-port")
        parser.add_argument("--db-name")
        parser.add_argument("--db-user")
        parser.add_argument("--db-password")
        # SQLite
        parser.add_argument("--sqlite-path")
        # Secrets
        parser.add_argument("--secret-key")
        parser.add_argument("--no-generate-secret", action="store_true")
        # Admin
        parser.add_argument("--create-admin", action="store_true")
        parser.add_argument("--admin-username")
        parser.add_argument("--admin-email")
        parser.add_argument("--admin-password")
        # Production hardening
        parser.add_argument("--prod", action="store_true", help="Enable production prompts and defaults.")
        parser.add_argument("--allowed-hosts", help="Comma-separated hostnames, e.g. 'example.com,www.example.com'")
        parser.add_argument(
            "--csrf-trusted-origins",
            help="Comma-separated origins with scheme, e.g. 'https://example.com,https://www.example.com'",
        )
        parser.add_argument("--site-url", help="Canonical site URL, e.g. 'https://example.com'")
        parser.add_argument("--ssl-redirect", choices=["1", "0"])
        parser.add_argument("--hsts-seconds", type=int)
        parser.add_argument("--hsts-include-subdomains", choices=["1", "0"])
        parser.add_argument("--hsts-preload", choices=["1", "0"])
        parser.add_argument(
            "--proxy-ssl-header",
            help="Header tuple as 'HTTP_X_FORWARDED_PROTO,https' if behind proxy.",
        )
        parser.add_argument("--session-cookie-secure", choices=["1", "0"])
        parser.add_argument("--csrf-cookie-secure", choices=["1", "0"])
        # X (Twitter) API integration
        parser.add_argument(
            "--enable-x-api", action="store_const", const=True, default=None,
            help="Enable X (Twitter) API integration for posting articles."
        )
        parser.add_argument("--x-client-id", help="X OAuth 2.0 Client ID")
        parser.add_argument("--x-client-secret", help="X OAuth 2.0 Client Secret")
        parser.add_argument(
            "--x-redirect-uri",
            help="X OAuth callback URL (e.g. http://127.0.0.1:8000/x/callback/)"
        )
        parser.add_argument(
            "--x-post-on-approval", choices=["1", "0"],
            help="Enable automatic posting to X when articles are approved."
        )

    def handle(self, *args, **opts):
        nonint = bool(opts.get("non_interactive"))
        in_docker = str(os.environ.get("RUNNING_IN_DOCKER", "")).lower() in {
            "1",
            "true",
            "yes",
        }

        # settings.BASE_DIR points to project folder with manage.py
        project_root = Path(settings.BASE_DIR)
        env_file = project_root / ".env"
        existing_env = _read_env(env_file)

        self.stdout.write(self.style.MIGRATE_HEADING("=== Bootstrap (.env) ==="))

        # --- DB selection ---
        db_choice = (opts.get("db") or "").lower()
        if not db_choice:
            existing_engine = existing_env.get("DB_ENGINE", "").lower()
            if "mysql" in existing_engine:
                db_choice = "mysql"
            elif "sqlite" in existing_engine:
                db_choice = "sqlite"
            elif in_docker:
                db_choice = "sqlite"
        if db_choice not in {"mysql", "sqlite"}:
            if nonint:
                db_choice = "sqlite"
            else:
                self.stdout.write("Choose database engine:\n  1) MySQL/MariaDB\n  2) SQLite (dev only)")
                default_choice = "1" if db_choice != "sqlite" else "2"
                db_choice = "mysql" if _prompt("Select [1/2]", default_choice) == "1" else "sqlite"

        env_updates: Dict[str, str] = {}

        if db_choice == "mysql":
            default_host = existing_env.get("DB_HOST", "127.0.0.1")
            default_port = existing_env.get("DB_PORT", "3306")
            default_name = existing_env.get("DB_NAME", "newsapp")
            default_user = existing_env.get("DB_USER", "root")
            existing_pwd = existing_env.get("DB_PASSWORD", "")

            host = opts.get("db_host") or (
                default_host if nonint else _prompt("DB host", default_host)
            )
            port = opts.get("db_port") or (
                default_port if nonint else _prompt("DB port", default_port)
            )
            name = opts.get("db_name") or (
                default_name if nonint else _prompt("DB name", default_name)
            )
            user = opts.get("db_user") or (
                default_user if nonint else _prompt("DB user", default_user)
            )

            pwd = opts.get("db_password")
            if pwd is None:
                if nonint:
                    pwd = existing_pwd
                else:
                    if existing_pwd:
                        prompt = "DB password (leave blank to keep current)"
                        entered = getpass.getpass(f"{prompt}: ")
                        pwd = entered or existing_pwd
                    else:
                        pwd = _prompt("DB password", secret=True)

            self.stdout.write("Checking MySQL/MariaDB connection…")
            try:
                created = _create_mysql_db_if_needed(host, port, name, user, pwd)
                if created:
                    self.stdout.write(
                        self.style.SUCCESS(f"✓ Created database '{name}'")
                    )
                else:
                    self.stdout.write(
                        self.style.SUCCESS(f"✓ Database '{name}' already exists")
                    )
            except RuntimeError as e:
                self.stderr.write(self.style.ERROR(str(e)))
                self.stderr.write(
                    "Hint: install `PyMySQL` (easier) or `mysqlclient` and "
                    "ensure the user has CREATE DATABASE privileges"
                )
                raise SystemExit(1)

            self.stdout.write("Testing database connection…")
            try:
                _test_mysql(host, port, name, user, pwd)
            except RuntimeError as e:
                self.stderr.write(self.style.ERROR(str(e)))
                raise SystemExit(1)
            self.stdout.write(self.style.SUCCESS("✓ MySQL/MariaDB OK"))

            env_updates.update(
                {
                    "DB_ENGINE": "django.db.backends.mysql",
                    "DB_HOST": host,
                    "DB_PORT": port,
                    "DB_NAME": name,
                    "DB_USER": user,
                    "DB_PASSWORD": pwd,
                }
            )
        else:
            default_sqlite = existing_env.get(
                "DB_NAME", str(project_root / "db.sqlite3")
            )
            sqlite_path = opts.get("sqlite_path") or (
                default_sqlite if nonint else _prompt("SQLite path", default_sqlite)
            )
            env_updates.update({
                "DB_ENGINE": "django.db.backends.sqlite3",
                "DB_NAME": sqlite_path,
            })
            self.stdout.write(
                self.style.SUCCESS(f"✓ Using SQLite at {sqlite_path}")
            )

        # Backup & write DB settings
        env_file.parent.mkdir(parents=True, exist_ok=True)
        if env_file.exists():
            shutil.copy2(env_file, env_file.with_suffix(".env.bak"))
            bak_name = env_file.with_suffix('.env.bak').name
            self.stdout.write(
                self.style.NOTICE(f"Backed up .env > {bak_name}")
            )
        _write_env(env_file, env_updates)
        self.stdout.write(self.style.SUCCESS(f"Wrote DB settings to {env_file.name}"))

        # --- SECRET_KEY (write once) ---
        existing_key = _read_env(env_file).get("DJANGO_SECRET_KEY", "")
        if existing_key:
            self.stdout.write(self.style.NOTICE("SECRET_KEY already present; unchanged."))
        else:
            secret_key = opts.get("secret_key")
            if not secret_key:
                if opts.get("no_generate_secret"):
                    if nonint:
                        self.stderr.write(self.style.ERROR(
                            "--no-generate-secret in non-interactive mode "
                            "requires --secret-key"
                        ))
                        raise SystemExit(2)
                    manual = _prompt("Enter SECRET_KEY (long random string)", "")
                    if not manual:
                        self.stderr.write(self.style.ERROR("SECRET_KEY required; aborting."))
                        raise SystemExit(2)
                    secret_key = manual
                else:
                    try:
                        from django.core.management.utils import get_random_secret_key

                        secret_key = get_random_secret_key()
                    except Exception:
                        import secrets

                        secret_key = secrets.token_urlsafe(64)
                    self.stdout.write(self.style.SUCCESS("✓ Generated SECRET_KEY"))
            _write_env(env_file, {"DJANGO_SECRET_KEY": secret_key})
            self.stdout.write(self.style.SUCCESS("Saved SECRET_KEY to .env"))

        # --- X (Twitter) API Integration ---
        self.stdout.write(self.style.MIGRATE_HEADING("\n=== X (Twitter) API Integration ==="))
        self.stdout.write(
            "Connect your app to X (Twitter) to allow users to post articles.\n"
            "You'll need OAuth 2.0 credentials from the X Developer Portal.\n"
            "Create an app at https://developer.twitter.com/en/portal/dashboard\n"
        )
        existing_env = _read_env(env_file)
        existing_x_id = existing_env.get("X_CLIENT_ID", "")
        existing_x_secret = existing_env.get("X_CLIENT_SECRET", "")
        existing_x_redirect = existing_env.get("X_REDIRECT_URI", "")
        existing_x_post = existing_env.get("X_POST_ON_APPROVAL", "")

        enable_x = opts.get("enable_x_api")
        if existing_x_id:
            self.stdout.write(
                self.style.NOTICE("X API settings already present.")
            )
            if enable_x is None and not nonint:
                enable_x = _prompt(
                    "Update X API settings now? [y/N]", "n"
                ).lower().startswith("y")
        else:
            if enable_x is None and not nonint:
                enable_x = _prompt(
                    "Configure X API integration now? [Y/n]", "y"
                ).lower().startswith("y")

        if enable_x is None:
            enable_x = False

        if enable_x:
            x_client_id = opts.get("x_client_id")
            if x_client_id is None:
                if nonint:
                    x_client_id = existing_x_id
                else:
                    x_client_id = _prompt("X Client ID", existing_x_id or None)

            x_client_secret = opts.get("x_client_secret")
            if x_client_secret is None:
                if nonint:
                    x_client_secret = existing_x_secret
                else:
                    if existing_x_secret:
                        secret_label = "X Client Secret (leave blank to keep current)"
                        entered = getpass.getpass(f"{secret_label}: ")
                        x_client_secret = entered or existing_x_secret
                    else:
                        x_client_secret = _prompt("X Client Secret", secret=True)

            # Redirect URI is fixed by the integration (display for FYI only)
            default_redirect = "http://127.0.0.1:8000/x/callback/"
            x_redirect_uri = default_redirect
            self.stdout.write(
                self.style.NOTICE(f"X OAuth Redirect URI (fixed): {x_redirect_uri}")
            )

            x_post_on_approval = opts.get("x_post_on_approval")
            if x_post_on_approval is None:
                existing_post = existing_x_post.lower() in {"1", "true", "yes", "y"}
                if nonint:
                    x_post_on_approval = "1" if existing_post or not existing_x_post else "0"
                else:
                    default_post = "y" if existing_post or not existing_x_post else "n"
                    x_post_on_approval = "1" if _prompt(
                        "Auto-post to X when articles are approved?", default_post
                    ).lower().startswith("y") else "0"

            x_env = {
                "X_CLIENT_ID": x_client_id,
                "X_CLIENT_SECRET": x_client_secret,
                "X_REDIRECT_URI": x_redirect_uri,
                "X_POST_ON_APPROVAL": "true" if x_post_on_approval == "1" else "false",
            }
            _write_env(env_file, x_env)
            self.stdout.write(
                self.style.SUCCESS("✓ Saved X API settings to .env")
            )
            if not x_client_id or not x_client_secret:
                self.stdout.write(self.style.WARNING(
                    "Note: X API credentials are incomplete. "
                    "Add them to .env later to enable X integration."
                ))

        # --- Production hardening ---
        if opts.get("prod"):
            self.stdout.write(
                self.style.MIGRATE_HEADING("\n=== Production settings ===")
            )
            default_hosts = "example.com,www.example.com"
            ah = opts.get("allowed_hosts") or (
                None if nonint else _prompt(
                    "ALLOWED_HOSTS (comma-separated)", default_hosts
                )
            )
            ah_csv = _csv(ah or "")
            if not ah_csv:
                self.stderr.write(self.style.ERROR("--prod requires ALLOWED_HOSTS"))
                raise SystemExit(2)

            first_host = ah_csv.split(',')[0]
            default_origin = f"https://{first_host}"
            cto = opts.get("csrf_trusted_origins") or (
                None if nonint else _prompt(
                    "CSRF_TRUSTED_ORIGINS (comma, include scheme)", default_origin
                )
            )
            cto_csv = _csv(cto or "")
            site_url = opts.get("site_url") or (
                None if nonint else _prompt("Site URL", default_origin)
            )

            ssl_redirect = opts.get("ssl_redirect") or ("1" if not nonint else "1")
            hsts_seconds = (
                opts.get("hsts_seconds") if opts.get("hsts_seconds") is not None else 31536000
            )
            hsts_sub = opts.get("hsts_include_subdomains") or ("1" if not nonint else "1")
            hsts_pre = opts.get("hsts_preload") or ("0" if not nonint else "0")
            ses_secure = opts.get("session_cookie_secure") or ("1" if not nonint else "1")
            csrf_secure = opts.get("csrf_cookie_secure") or ("1" if not nonint else "1")
            proxy_hdr = opts.get("proxy_ssl_header")
            if proxy_hdr is None and not nonint:
                behind_proxy = _prompt("Behind reverse proxy terminating TLS? [y/N]", "y").lower().startswith("y")
                proxy_hdr = "HTTP_X_FORWARDED_PROTO,https" if behind_proxy else ""

            prod_env = {
                "DEBUG": "0",
                "ALLOWED_HOSTS": ah_csv,
                "CSRF_TRUSTED_ORIGINS": cto_csv,
                "SITE_URL": (site_url or ""),
                "SECURE_SSL_REDIRECT": ssl_redirect,
                "SECURE_HSTS_SECONDS": str(hsts_seconds),
                "SECURE_HSTS_INCLUDE_SUBDOMAINS": hsts_sub,
                "SECURE_HSTS_PRELOAD": hsts_pre,
                "SESSION_COOKIE_SECURE": ses_secure,
                "CSRF_COOKIE_SECURE": csrf_secure,
            }
            if proxy_hdr:
                prod_env["SECURE_PROXY_SSL_HEADER"] = proxy_hdr
                prod_env["USE_X_FORWARDED_HOST"] = "1"
            _write_env(env_file, prod_env)
            self.stdout.write(self.style.SUCCESS("✓ Wrote production security settings to .env"))
        else:
            _write_env(env_file, {"DEBUG": "1"})

        # --- Run migrations and optional superuser in a new process ---
        self.stdout.write(self.style.MIGRATE_LABEL("\nRunning makemigrations…"))
        _run_manage(["makemigrations"], project_root)
        self.stdout.write(self.style.SUCCESS("✓ makemigrations complete"))

        self.stdout.write(self.style.MIGRATE_LABEL("Running migrate…"))
        _run_manage(["migrate"], project_root)
        self.stdout.write(self.style.SUCCESS("✓ migrate complete"))

        # Optional superuser
        User = get_user_model()
        if User.objects.filter(is_superuser=True).exists():
            self.stdout.write(
                self.style.NOTICE("Superuser already exists; skipping creation.")
            )
        elif opts.get("create_admin") or (
            not nonint and _prompt("Create admin user now? [y/N]", "n").lower().startswith("y")
        ):
            username = opts.get("admin_username") or (
                "admin" if nonint else _prompt("Admin username", "admin")
            )
            email = opts.get("admin_email") or (
                "admin@example.com" if nonint else _prompt("Admin email", "admin@example.com")
            )
            password = opts.get("admin_password") or (
                "" if nonint else getpass.getpass("Admin password: ")
            )
            if not password:
                self.stderr.write(
                    self.style.WARNING("No admin password provided; skipping superuser creation.")
                )
            else:
                env = {
                    "DJANGO_SUPERUSER_USERNAME": username,
                    "DJANGO_SUPERUSER_EMAIL": email,
                    "DJANGO_SUPERUSER_PASSWORD": password,
                }
                self.stdout.write(self.style.MIGRATE_LABEL("Creating superuser…"))
                _run_manage(["createsuperuser", "--noinput"], project_root, extra_env=env)
                self.stdout.write(self.style.SUCCESS("✓ Superuser created"))

        # Seed roles/permissions
        self.stdout.write(self.style.MIGRATE_LABEL("\nInitializing groups/permissions…"))
        _run_manage(["setup_roles"], project_root)
        self.stdout.write(self.style.SUCCESS("✓ init roles done"))
        self.stdout.write(self.style.SUCCESS("\nAll set ✅"))
