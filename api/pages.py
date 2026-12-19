"""Страница, которую видит пользователь после входа через Яндекс / VK (в браузере телефона)."""
import html

_TEMPLATE = """<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>КиноКот — вход</title>
<style>
  body {{ margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
         font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
         background:#14161c; color:#f1f1f4; }}
  .card {{ max-width:360px; padding:32px 28px; text-align:center; }}
  .icon {{ font-size:56px; }}
  h1 {{ font-size:22px; margin:16px 0 8px; }}
  p {{ color:#a9adb8; line-height:1.5; margin:0; }}
</style></head>
<body><div class="card">
  <div class="icon">{icon}</div>
  <h1>{title}</h1>
  <p>{text}</p>
</div></body></html>"""


def result_page(ok: bool) -> str:
    if ok:
        return _TEMPLATE.format(icon="🐈", title="Готово!",
                                text="Вход подтверждён. Вернитесь в приложение КиноКот — "
                                     "оно продолжит само. Эту вкладку можно закрыть.")
    return _TEMPLATE.format(icon="😿", title="Не получилось войти",
                            text=html.escape("Ссылка устарела или вход отменён. "
                                             "Вернитесь в приложение и попробуйте ещё раз."))
