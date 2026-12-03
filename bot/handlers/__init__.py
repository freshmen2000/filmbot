from . import card, carousel, common, library, quiz, reports, review, search

# Порядок важен: кнопки меню и команды раньше всего, свободный текст (поиск) — последним.
routers = [
    common.router,
    review.router,
    quiz.router,
    carousel.router,
    card.router,
    library.router,
    reports.router,
    search.router,
]
