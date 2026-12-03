from . import (
    card,
    carousel,
    common,
    importer,
    inline,
    library,
    person,
    quiz,
    reports,
    review,
    search,
    taste,
    vote,
)

# Порядок важен: команды и кнопки меню раньше всего, ожидание текста (отзыв, импорт) — до поиска,
# свободный текст (поиск) — последним.
routers = [
    common.router,
    review.router,
    importer.router,
    quiz.router,
    carousel.router,
    card.router,
    person.router,
    inline.router,
    taste.router,
    vote.router,
    library.router,
    reports.router,
    search.router,
]
