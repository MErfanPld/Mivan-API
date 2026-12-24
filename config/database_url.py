"""Parse a trusted deployment DATABASE_URL without allowing libpq option injection."""
from urllib.parse import urlsplit, parse_qs, unquote
from django.core.exceptions import ImproperlyConfigured


def postgres_database_url(value, *, ssl_root_cert="", max_age=60):
    try:
        split = urlsplit(value)
        user = unquote(split.username or "")
        password = unquote(split.password or "")
        name = unquote(split.path.removeprefix("/"))
        host = split.hostname
        port = split.port or 5432
        query = parse_qs(split.query, keep_blank_values=True, strict_parsing=True)
        if split.scheme not in {"postgresql", "postgres"} or split.fragment or not all((user,password,name,host)):
            raise ValueError
        if "/" in name or "\x00" in user+password+name or set(query)-{"sslmode"}:
            raise ValueError
        sslmode = query.get("sslmode", ["require"])
        if len(sslmode) != 1 or sslmode[0] not in {"require", "verify-ca", "verify-full"}:
            raise ValueError
        options={"connect_timeout":5,"sslmode":sslmode[0]}
        if ssl_root_cert:
            options["sslrootcert"] = ssl_root_cert
        return {
            "ENGINE":"django.db.backends.postgresql", "NAME":name, "USER":user,
            "PASSWORD":password, "HOST":host, "PORT":str(port), "CONN_MAX_AGE":max_age,
            "CONN_HEALTH_CHECKS":True,"OPTIONS":options,
        }
    except (ValueError,TypeError,UnicodeError):
        # Never include the connection string or password in the error/log.
        raise ImproperlyConfigured("DATABASE_URL must be a PostgreSQL URL with a password and TLS (sslmode=require or verified TLS).") from None
