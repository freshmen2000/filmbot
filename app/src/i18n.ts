import { Preferences } from '@capacitor/preferences'

/** Язык интерфейса. Ключ — русская строка, в словаре — английский перевод; {x} подставляется из vars. */
export type Lang = 'ru' | 'en'

const KEY = 'kinokot.lang'
let current: Lang = 'ru'

export const lang = () => current

/** Читаем язык до первого рендера (main.tsx). Без сохранённого выбора — язык телефона. */
export async function initLang(): Promise<void> {
  const { value } = await Preferences.get({ key: KEY }).catch(() => ({ value: null }))
  if (value === 'ru' || value === 'en') current = value
  else current = (navigator.language || 'ru').toLowerCase().startsWith('ru') ? 'ru' : 'en'
  document.documentElement.lang = current
}

/** Смена языка: сохраняем и перезапускаем интерфейс — все экраны и данные TMDB придут на новом языке. */
export async function setLang(value: Lang): Promise<void> {
  await Preferences.set({ key: KEY, value })
  window.location.reload()
}

export const locale = () => (current === 'en' ? 'en-US' : 'ru-RU')

export function t(ru: string, vars?: Record<string, string | number>): string {
  let s = current === 'en' ? (EN[ru] ?? ru) : ru
  if (vars) for (const [k, v] of Object.entries(vars)) s = s.split(`{${k}}`).join(String(v))
  return s
}

/** Число + слово с нужным окончанием: plural(3, 'кадр', 'кадра', 'кадров', 'frame', 'frames'). */
export function plural(n: number, one: string, few: string, many: string, enOne: string, enMany: string): string {
  if (current === 'en') return `${n} ${n === 1 ? enOne : enMany}`
  const m10 = n % 10
  const m100 = n % 100
  const w = m10 === 1 && m100 !== 11 ? one : m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14) ? few : many
  return `${n} ${w}`
}

const EN: Record<string, string> = {
  // вкладки и общее
  'Главная': 'Home',
  'Поиск': 'Search',
  'Квиз': 'Quiz',
  'Мои': 'My films',
  'Профиль': 'Profile',
  'Повторить': 'Retry',
  'Все': 'All',
  'Загружаю…': 'Loading…',
  'Показать ещё': 'Show more',
  'Назад': 'Back',
  '{h} ч {m} мин': '{h} h {m} min',
  '{h} ч': '{h} h',
  '{m} мин': '{m} min',
  'Ошибка': 'Error',
  'Ошибка: {code}': 'Error: {code}',
  'Время на вход истекло. Попробуйте ещё раз.': 'Sign-in timed out. Please try again.',
  'Данные о фильмах — TMDB. Этот продукт использует API TMDB, но не одобрен и не сертифицирован TMDB.':
    'Movie data by TMDB. This product uses the TMDB API but is not endorsed or certified by TMDB.',
  'Браузер': 'Browser',

  // ошибки API
  'Нет связи с сервером КиноКота. Проверьте интернет.': "Can't reach the KinoKot server. Check your connection.",
  'Слишком много попыток. Подождите немного.': 'Too many attempts. Please wait a bit.',
  'Этот аккаунт уже привязан к другому профилю КиноКота.': 'This account is already linked to another KinoKot profile.',
  'Этот способ входа уже привязан.': 'This sign-in method is already linked.',
  'Этот способ входа сейчас недоступен.': 'This sign-in method is unavailable right now.',
  'Сервис входа ответил ошибкой. Попробуйте ещё раз.': 'The sign-in service returned an error. Please try again.',
  'Вход отменён.': 'Sign-in cancelled.',
  'База фильмов сейчас не отвечает. Попробуйте через минуту.': 'The movie database is not responding. Try again in a minute.',
  'Распознавание кадров сейчас не работает. Попробуйте позже.': 'Frame recognition is down right now. Try again later.',
  'Поиск по кадру выключен на сервере.': 'Frame search is turned off on the server.',
  'Индекс кадров ещё готовится.': 'The frame index is still being built.',
  'Не получилось прочитать картинку.': "Couldn't read the image.",
  'Не получилось придумать вопрос. Попробуйте ещё раз.': "Couldn't come up with a question. Please try again.",
  'Вопрос устарел — берём следующий.': 'The question expired — taking the next one.',
  'Ничего не нашлось.': 'Nothing found.',
  'Нужно войти заново.': 'Please sign in again.',
  'Аккаунт не найден. Войдите заново.': 'Account not found. Please sign in again.',
  'Комната не найдена. Проверьте код.': 'Room not found. Check the code.',
  'В комнате уже 10 игроков.': 'The room already has 10 players.',
  'Игра в этой комнате уже закончилась.': 'The game in this room is already over.',
  'Это может сделать только ведущий.': 'Only the host can do that.',
  'Вопрос уже закрыт.': 'This question is already closed.',
  'Вы не в этой комнате.': "You're not in this room.",
  'Сервер занят, попробуйте ещё раз.': 'The server is busy, please try again.',

  // главная
  'Что посмотрим сегодня?': 'What shall we watch today?',
  'Под настроение': 'By mood',
  '🎭 Под настроение': '🎭 By mood',
  'Выбираю…': 'Picking…',
  'Случайный': 'Random',
  'По кадру': 'By frame',

  // кадр
  'Поиск по кадру': 'Search by frame',
  'Выберите 1–3 кадра из одного фильма: скриншоты без рамок, подписей и интерфейса плеера. Чем больше кадров, тем точнее.':
    'Pick 1–3 frames from the same film: screenshots without borders, subtitles or player controls. More frames, better accuracy.',
  'Убрать': 'Remove',
  'кадр': 'frame',
  'Ищу…': 'Searching…',
  'Найти фильм': 'Find the film',
  'Найти фильм по {n} кадрам': 'Find the film by {n} frames',
  'Сравниваю с десятками тысяч кадров…': 'Comparing with tens of thousands of frames…',
  'Не узнаю этот кадр 😿': "I don't recognise this frame 😿",
  'Лучше всего получается с кадрами из известных фильмов. Попробуйте другой кадр или добавьте ещё 1–2 из того же фильма.':
    'Works best with frames from well-known films. Try another frame or add 1–2 more from the same film.',
  '🎯 Это, скорее всего:': '🎯 Most likely this is:',
  '🤔 Больше всего похоже на:': '🤔 Looks most like:',
  'Сходство кадра: {p}%': 'Frame similarity: {p}%',
  'Открыть карточку →': 'Open details →',
  'Добавьте ещё кадр из этого фильма — так я буду точнее.': "Add another frame from this film — I'll be more accurate.",
  'Ещё возможные варианты': 'Other possible matches',

  // библиотека
  'Мои фильмы': 'My films',
  'просмотрено': 'watched',
  'часов кино': 'hours of film',
  'средняя оценка': 'average rating',
  'Любимый жанр: {g}': 'Favourite genre: {g}',
  '🔗 Общий список с ботом @KinoKot4u_bot': '🔗 List shared with the @KinoKot4u_bot bot',
  'Хочу посмотреть': 'Watchlist',
  'Просмотрено': 'Watched',
  'Здесь будут фильмы, которые вы отметили «Хочу посмотреть».': "Films you add to your watchlist will appear here.",
  'Оцените просмотренный фильм в его карточке — он появится здесь.': "Rate a film you've seen on its page — it'll show up here.",

  // вход
  'Яндекс ID': 'Yandex ID',
  'Откройте бота КиноКот в Telegram и проверьте код:': 'Open the KinoKot bot in Telegram and check the code:',
  'Нажмите «✅ Это я», только если в боте тот же код. Потом вернитесь сюда.':
    'Tap “✅ Это я” (It’s me) only if the bot shows the same code. Then come back here.',
  'Подтвердите вход на странице {p} и вернитесь в приложение.': 'Confirm sign-in on the {p} page and come back to the app.',
  'Ждём подтверждения': 'Waiting for confirmation',
  'Открыть Telegram': 'Open Telegram',
  'Открыть страницу входа': 'Open the sign-in page',
  'Отмена': 'Cancel',
  'КиноКот': 'KinoKot',
  'Фильмы под настроение, поиск по кадру и киноквизы': 'Films for your mood, search by frame and movie quizzes',
  'Войти через {p}': 'Sign in with {p}',
  'заработает после подключения домена': 'available once the domain is connected',
  'Входим…': 'Signing in…',
  'Продолжить без регистрации': 'Continue without an account',
  'Без регистрации можно искать фильмы и играть. Вход нужен, чтобы сохранить библиотеку и связать её с ботом.':
    'Without an account you can search films and play. Sign in to keep your library and link it with the bot.',

  // настроение
  'Собираю подборку…': 'Putting a selection together…',
  'Вопрос {n} из {total}': 'Question {n} of {total}',
  'Готово — показать фильмы': 'Done — show films',
  '← Предыдущий вопрос': '← Previous question',

  // фильм
  '▶ Трейлер': '▶ Trailer',
  '➕ Хочу посмотреть': '➕ Add to watchlist',
  '✓ В «Хочу посмотреть»': '✓ In watchlist',
  '✓ Просмотрено': '✓ Watched',
  'убрать': 'remove',
  'Ваша оценка: {r}': 'Your rating: {r}',
  'Посмотрели? Оцените': 'Seen it? Rate it',
  'Режиссёр: ': 'Director: ',
  'В ролях': 'Cast',
  '🧐 Факты': '🧐 Facts',
  'Ещё факты ↓': 'More facts ↓',
  'Статья в Википедии ↗': 'Wikipedia article ↗',
  'Похожие фильмы': 'Similar films',

  // актёр
  '🏆 Лучшее': '🏆 Best',
  '🆕 Новинки': '🆕 Latest',
  '🎞 Все': '🎞 All',
  'Родился(ась): {d}': 'Born: {d}',
  'Здесь пока пусто.': 'Nothing here yet.',

  // профиль
  'Вы вошли в уже существующий профиль КиноКота.': 'You signed in to an existing KinoKot profile.',
  'Способ входа привязан.': 'Sign-in method linked.',
  'Гость': 'Guest',
  'Киноман': 'Movie lover',
  'Удалить аккаунт КиноКота? Профиль и способы входа будут удалены безвозвратно.':
    'Delete your KinoKot account? Your profile and sign-in methods will be removed permanently.',
  'Гостевой профиль': 'Guest profile',
  'Вход: {list}': 'Sign-in: {list}',
  'Сохраните прогресс': 'Save your progress',
  'Добавить способ входа': 'Add a sign-in method',
  'Гостевой профиль живёт только на этом телефоне. Привяжите вход — и библиотека не потеряется.':
    "A guest profile lives only on this phone. Link a sign-in method so you don't lose your library.",
  'Чтобы входить, даже если один из сервисов недоступен.': 'So you can sign in even if one of the services is down.',
  'Привязать {p}': 'Link {p}',
  'после подключения домена': 'once the domain is connected',
  'О приложении': 'About',
  'КиноКот {v}. Есть и бот в Telegram — @KinoKot4u_bot: если привязать Telegram, «Мои фильмы» будут общими в боте и в приложении.':
    'KinoKot {v}. There is also a Telegram bot, @KinoKot4u_bot (in Russian): link Telegram to share “My films” between the bot and the app.',
  'Выйти': 'Sign out',
  'Удалить аккаунт': 'Delete account',
  'Язык': 'Language',
  'Уведомления': 'Notifications',
  'Раз в 2–3 дня вечером: фильм на вечер по вашему вкусу, юбилеи фильмов и приглашение в квиз.':
    'Every 2–3 days in the evening: a film for tonight to your taste, film anniversaries and a quiz invite.',
  'Включены': 'On',
  'Выключены': 'Off',
  'Разрешите уведомления для КиноКота в настройках телефона.': 'Allow notifications for KinoKot in your phone settings.',
  'Уведомления приходят только в приложении для Android.': 'Notifications are only available in the Android app.',

  // квиз
  'КиноКвиз': 'KinoQuiz',
  '{s} из {total}': '{s} of {total}',
  'Киноман уровня «бог»! 🏆': 'Movie god level! 🏆',
  'Отличный результат! 🎬': 'Great score! 🎬',
  'Неплохо — ещё разок? 🍿': 'Not bad — one more go? 🍿',
  'Новый рекорд!': 'New record!',
  '10 вопросов: кадры без надписей, описания, слоганы, актёры, годы. Проверьте себя!':
    '10 questions: frames, plots, taglines, actors, years. Test yourself!',
  'Ваш рекорд: {s} из {total}': 'Your record: {s} of {total}',
  'Сыграть ещё': 'Play again',
  '🙋 Играть одному': '🙋 Play solo',
  '🎉 Компанией на одном телефоне': '🎉 Party on one phone',
  '🌐 Онлайн с друзьями': '🌐 Online with friends',
  'Каждый на своём телефоне — по коду комнаты, хоть из разных городов.':
    'Everyone on their own phone — join by room code, even from different cities.',
  'Вопрос {n}/{total}': 'Question {n}/{total}',
  'Очки: {s}': 'Score: {s}',
  'Придумываю вопрос…': 'Thinking up a question…',
  '✅ Верно!': '✅ Correct!',
  '❌ Мимо': '❌ Wrong',
  'О фильме': 'About the film',
  'Итоги': 'Results',
  'Дальше →': 'Next →',

  // компанией
  'Команда': 'Team',
  'Игрок': 'Player',
  '🎉 Компанией': '🎉 Party',
  'Один телефон на всех: отвечаете по очереди и передаёте телефон дальше.':
    'One phone for everyone: take turns answering and pass the phone on.',
  '🙋 Каждый за себя': '🙋 Every player for themselves',
  '👥 Командами': '👥 In teams',
  'Команды': 'Teams',
  'Игроки': 'Players',
  '＋ Добавить команду': '＋ Add a team',
  '＋ Добавить игрока': '＋ Add a player',
  'Вопросов на команду': 'Questions per team',
  'Вопросов на игрока': 'Questions per player',
  '{n} секунд на ответ. Верно — 10 очков и до 5 бонусных за скорость.':
    '{n} seconds per answer. Correct — 10 points plus up to 5 bonus for speed.',
  'Начать игру': 'Start the game',
  '{name} побеждает!': '{name} wins!',
  '{r}/{total} верно': '{r}/{total} correct',
  '⚡ Самый быстрый ответ: {name} — {t} с': '⚡ Fastest answer: {name} — {t} s',
  '🔁 Реванш': '🔁 Rematch',
  'Ход {n}/{total}': 'Turn {n}/{total}',
  'Закончить игру?': 'End the game?',
  'Закончить': 'End',
  'Передайте телефон': 'Pass the phone to',
  'Вопрос появится, когда нажмёте кнопку. Остальные — не подглядывать! 🙈':
    'The question appears when you tap the button. Everyone else — no peeking! 🙈',
  'Я готов(а)!': "I'm ready!",
  'Готовлю вопрос…': 'Preparing a question…',
  '✅ Верно! +{p}': '✅ Correct! +{p}',
  '⏰ Время вышло': "⏰ Time's up",
  'Итоги 🏆': 'Results 🏆',
  'Дальше: {name} →': 'Next: {name} →',

  // онлайн
  '🌐 Онлайн-квиз': '🌐 Online quiz',
  'Создать комнату': 'Create a room',
  'Войти по коду': 'Join with a code',
  'Код комнаты': 'Room code',
  'Ваше имя в игре': 'Your name in the game',
  'Вопросов в игре': 'Questions',
  'Создаю комнату…': 'Creating a room…',
  'Вхожу…': 'Joining…',
  'Войти': 'Join',
  'Позовите друзей: пусть откроют КиноКот → Квиз → Онлайн и введут код.':
    'Invite friends: they open KinoKot → Quiz → Online and enter the code.',
  '📨 Пригласить в Telegram': '📨 Invite via Telegram',
  'Скопировать приглашение': 'Copy the invitation',
  'Скопировано': 'Copied',
  'Ждём игроков ({n}/10)': 'Waiting for players ({n}/10)',
  'ведущий': 'host',
  'вы': 'you',
  'не в сети': 'offline',
  'Выгнать {name}?': 'Kick {name}?',
  'Начать — {n}': 'Start — {n}',
  'Ждём, когда ведущий начнёт игру…': 'Waiting for the host to start…',
  'Выйти из комнаты?': 'Leave the room?',
  'Ответили {a} из {n}': '{a} of {n} answered',
  'Ответ принят — ждём остальных': 'Answer locked in — waiting for the others',
  'Следующий вопрос через {s} с': 'Next question in {s} s',
  'Итоги через {s} с': 'Results in {s} s',
  'Таблица': 'Leaderboard',
  'Ещё партию': 'Play another round',
  'Ведущий может начать новую партию.': 'The host can start another round.',
  'Сыграем в КиноКвиз? Код комнаты: {code}': "Let's play KinoQuiz! Room code: {code}",
  'Открой КиноКот → Квиз → Онлайн с друзьями и введи код {code}': 'Open KinoKot → Quiz → Online with friends and enter the code {code}',
  'Нет связи — переподключаюсь…': 'Connection lost — reconnecting…',

  // кино-итоги
  'Собираю ваши итоги…': 'Putting your recap together…',
  'Кино-итоги {year}': 'KinoKot recap {year}',
  '🎬 Кино-итоги {year}': '🎬 KinoKot recap {year}',
  'Пока нечего подводить: отметьте фильмы, которые посмотрели в этом году, — в их карточке «Посмотрели? Оцените».':
    'Nothing to sum up yet: mark the films you watched this year — on a film page, “Seen it? Rate it”.',
  'Мои кино-итоги {year}': 'My {year} in film',
  'Закрыть': 'Close',
  'Дальше': 'Next',
  '📤 Поделиться': '📤 Share',
  'Все слайды': 'All slides',
  'Ваш {year} в кино': 'Your {year} in film',
  'Кино-итоги года: фильм года, топ, цифры — можно поделиться в сторис':
    'Your year recap: film of the year, top picks and numbers — ready to share',

  // вместе
  'Вместе': 'Together',
  '🍿 Что смотрим вместе': '🍿 Watch together',
  'Каждый листает одни и те же фильмы на своём телефоне: ❤️ — хочу, ✕ — нет. Как только всем понравился один фильм — совпадение!':
    'Everyone swipes the same films on their own phone: ❤️ — yes, ✕ — no. As soon as everyone likes the same film, it’s a match!',
  'Откуда брать фильмы': 'Where the films come from',
  'Наши «Хочу посмотреть»': 'Our watchlists',
  'Популярное': 'Popular',
  'Общая колода из списков всех участников. Если там мало фильмов, добавим популярные.':
    "One deck from everyone's watchlists. If there aren't enough, we'll add popular films.",
  'Хорошие популярные фильмы, можно выбрать жанр.': 'Good popular films — pick a genre if you like.',
  'Любой жанр': 'Any genre',
  'комедия': 'comedy', 'боевик': 'action', 'драма': 'drama', 'фантастика': 'sci-fi', 'триллер': 'thriller',
  'ужасы': 'horror', 'мелодрама': 'romance', 'мультфильм': 'animation', 'приключения': 'adventure',
  'криминал': 'crime', 'детектив': 'mystery', 'фэнтези': 'fantasy',
  'Выбираем, что посмотреть, в КиноКоте! Код комнаты: {code}': "Let's pick a film together in KinoKot! Room code: {code}",
  'Открой КиноКот → «Вместе» → «Войти по коду»': 'Open KinoKot → “Together” → “Join with a code”',
  'Пусть остальные откроют КиноКот → «Вместе» → «Войти по коду».': 'Others open KinoKot → “Together” → “Join with a code”.',
  'В комнате ({n})': 'In the room ({n})',
  'Собираю колоду…': 'Building the deck…',
  'Начать — все в сборе': "Start — everyone's here",
  'Ждём, когда ведущий начнёт…': 'Waiting for the host to start…',
  'Не хочу': 'Nope',
  'Хочу': 'Want',
  'Все досмотрели колоду': 'Everyone finished the deck',
  'Вы всё пролистали!': "You've swiped them all!",
  'Ждём остальных: закончили {a} из {n}': 'Waiting for the others: {a} of {n} done',
  'Полного совпадения нет, но вот что понравилось больше всего:': 'No perfect match, but these got the most likes:',
  '🔁 Новая колода': '🔁 New deck',
  '🎉 Совпадения ({n})': '🎉 Matches ({n})',
  '🎉 Совпадение!': "🎉 It's a match!",
  'Этот фильм хотят посмотреть все': 'Everyone wants to watch this one',
  'Листать дальше': 'Keep swiping',

  // результаты и поиск
  'Ничего не нашлось 😿': 'Nothing found 😿',
  'Название, актёр или «что-то как…»': 'Title, actor or “something like…”',
  'Найти': 'Search',
  '📷 Найти фильм по кадру': '📷 Find a film by a frame',
  'Думаю над запросом…': 'Thinking about your query…',
  'Можно спросить так': 'Try asking',
  'Ничего не нашлось 😿 Попробуйте сформулировать иначе или пройдите опрос «Под настроение».':
    'Nothing found 😿 Try rephrasing or take the “By mood” quiz.',
}
