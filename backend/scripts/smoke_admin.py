from django.contrib.auth import get_user_model
from django.test import Client


def main() -> None:
    User = get_user_model()
    user = User.objects.filter(is_superuser=True).first()
    print("superuser", bool(user), getattr(user, "username", None))
    client = Client()
    if not user:
        return
    client.force_login(user)

    for path in ("/admin/", "/admin/core/user/", "/admin/core/case/"):
        response = client.get(path)
        print(path, response.status_code)

    response = client.post(
        "/admin/set-timezone/",
        data=b'{"timezone":"Asia/Tashkent"}',
        content_type="application/json",
    )
    print("/admin/set-timezone/", response.status_code, response.content[:200])

    index = client.get("/admin/")
    body = index.content.decode("utf-8", "ignore")
    print("has Metrics/Метрики", ("Metrics" in body) or ("Метрики" in body))
    print("has x-data", "x-data" in body)
    print("has Operations/Операции", ("Operations" in body) or ("Операции" in body))
    print("has Crypto marketplace", "Crypto marketplace" in body)


if __name__ == "__main__":
    import django

    django.setup()
    main()
