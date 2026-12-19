# Публичный SEO-слой

Индексируемые страницы `vpn.twentur.com`, правила robots/sitemap, метаданные и
проверка результата в поисковых системах. Кабинет и админка остаются закрытыми
от индекса. Общие визуальные правила — в
[дизайн-системе](design-system/public-site.md), запуск — в
[развёртывании](deployment.md).

## Оглавление

- [Модель индексации](#модель-индексации)
- [Локаль](#локаль)
- [Метаданные и canonical](#метаданные-и-canonical)
- [robots и sitemap](#robots-и-sitemap)
- [Turnstile и авторизация](#turnstile-и-авторизация)
- [Поисковые системы](#поисковые-системы)
- [Проверка](#проверка)

## Модель индексации

`vpn.twentur.com` — канонический публичный продуктовый сайт и кабинет.
Публичные страницы отдают `200` без сессии и индексируются; кабинет, админка,
API и служебные экраны закрыты `noindex` и/или `Disallow`.

| Маршрут | Назначение | Индексация |
|---|---|---|
| `/` | Лендинг | `index, follow` |
| `/pricing` | Публичные тарифы | `index, follow`, если каталог доступен |
| `/features` | Возможности | `index, follow` |
| `/locations` | Локации тарифов | `index, follow`, если есть локации |
| `/how-to-connect`, `/guides/[slug]` | Инструкции | `index, follow` |
| `/terms` | Пользовательское соглашение | `index, follow` |
| `/privacy` | Политика конфиденциальности | `index, follow` |
| `/documents`, `/documents/[slug]` | Список и прочие документы | `index, follow` |
| `/information` | Хаб документов | `index, follow` |
| `/about`, `/contacts` | О проекте и поддержке | `index, follow` |
| `/faq` | FAQ после входа | без сессии redirect на `/login`, страница `noindex, nofollow`, `Disallow` |
| `/news`, `/news/[id]` | Новости после входа | без сессии redirect на `/login`, страница `noindex, nofollow`, `Disallow` |
| `/login` | Вход | `noindex, follow` |
| `/dashboard`, `/subscription`, `/balance`, `/referrals`, `/profile`, `/support`, `/admin` | Кабинет и админка | `noindex, nofollow` |
| `/turnstile`, `/503`, `/403`, `/404`, `/subscription/open` | Служебные экраны | `noindex` |
| `/status` | Статус сервиса | `noindex, follow` |
| `/r/*`, `/c/*` | Реферальные и кампанийные редиректы | не индексируются |
| `/api/**` | API | `Disallow` |

Старые адреса `?tab=` и `?document=` перенаправляются на чистые страницы:
`/faq`, `/news`, `/documents`, `/documents/[slug]`; для `terms` и `privacy`
установлены канонические `/terms` и `/privacy`, а `/documents/terms` и
`/documents/privacy` отвечают `308` на них. `/information?tab=faq` и
`/information?tab=news` ведут на защищённые `/faq` и `/news`, поэтому без
сессии браузер попадает на `/login?next=...`. Старый
`/information/news/[id]` перенаправляется на `/news/[id]`.

Запрос к лендингу `/` с действующей сессией получает redirect на `/dashboard`;
поисковые роботы без сессии видят прежнюю публичную главную. Это не меняет
`index, follow` и содержимое sitemap, но означает, что авторизованный
пользователь не может открыть публичный лендинг в том же браузере.

## Локаль

Локаль определяется системно: cookie `twentur_lang`, затем
`Accept-Language`, затем `ru`. В публичном пути нет `/ru` или `/en`, поэтому
один URL является каноническим для выбранного языка. Это сохраняет текущее
поведение проекта; при появлении отдельного международного направления
потребуется отдельное решение о language-specific URL и `hreflang`.

Публичные страницы содержат серверный HTML и не скрывают основной текст
клиентской анимацией. Язык документа задаётся в `<html lang>`.

## Метаданные и canonical

- Корневой layout задаёт `metadataBase`, шаблон заголовка, описание, иконку,
  Open Graph и `index, follow` по умолчанию.
- Каждая публичная страница задаёт собственные `title`, `description`,
  canonical, Open Graph и Twitter через `buildPageMetadata()`.
- Приватные layouts и служебные страницы переопределяют `robots`.
- `openGraph.locale` соответствует текущему языку: `ru_RU` или `en_US`.
- Цены, FAQ, документы и новости используют публичные backend-контракты;
  авторизованные данные в публичные страницы не попадают.
- JSON-LD: `Organization`, `WebSite`, `Product`/`Offer`, `FAQPage`,
  `WebPage`, `TechArticle`, `Article`.

## robots и sitemap

- `/robots.txt` создаётся `src/app/robots.ts`, разрешает публичные страницы и
  закрывает кабинет, админку, API авторизации/кабинета и служебные экраны.
  `/login` не закрывается, чтобы Google мог увидеть `noindex` и ссылки на
  документы.
- `/sitemap.xml` создаётся `src/app/sitemap.ts`, содержит только канонические
  публичные URL. Документы и новости добавляются из backend с учётом
  visibility; при недоступности backend остаются статические публичные
  маршруты.
- `/status` не входит в sitemap: это служебная страница с `noindex`.
- `robots.txt` и `sitemap.xml` не требуют сессии и не проходят через Turnstile.

## Turnstile и авторизация

- Проверка `always` применяется только к кабинету; публичные страницы и вход
  не редиректятся на `/turnstile`.
- `TurnstileProvider` подключён в кабинете и на экране входа; корневой layout
  больше не оборачивает весь сайт.
- Публичные страницы используют только публичные backend-контракты; закрытые
  данные и админские API не отдаются без сессии.
- Не добавляйте публичным страницам зависимость от cookie сессии для
  отображения основного контента.

## Поисковые системы

### Google Search Console

1. Добавить Domain property для `twentur.com` (DNS TXT) и/или URL-prefix для
   `https://vpn.twentur.com/`.
2. После деплоя проверить `/`, `/pricing`, `/terms`, `/privacy` через
   «Проверка URL» → «Проверить актуальную страницу».
3. Отправить `https://vpn.twentur.com/sitemap.xml` в «Файлы Sitemap».
4. Для прежней ошибки noindex нажать «Проверить исправление».
5. Следить за «Индексирование страниц», «Core Web Vitals» и «Улучшения».

### Яндекс.Вебмастер

1. Добавить `https://vpn.twentur.com` и подтвердить права через DNS.
2. Добавить sitemap в «Индексирование → Файлы Sitemap».
3. Отправить ключевые URL через «Переобход страниц».
4. Проверить «Диагностику», регион и склейку зеркал.
5. Метрика не является обязательной для индексации; счётчики добавляются
   только по отдельному решению с учётом CSP и приватности.

### Bing

Добавить сайт в Bing Webmaster Tools, отправить sitemap или использовать
IndexNow. Google IndexNow не использует; для него остаются sitemap и
внутренние ссылки. Ключ IndexNow лежит в `public/<key>.txt`; после
production-деплоя URL из sitemap отправляются командой
`docker compose exec -T frontend node scripts/indexnow.mjs`. Не запускайте
эту команду на development: она отправит dev-адреса во внешний сервис.

### Связанный сайт `twentur.com`

`twentur.com` — отдельный корпоративный сервис. Его текущая кнопка VPN ведёт
на `/c/twentur` (302), а `robots.txt` и `sitemap.xml` отвечают 404. Пока
владелец `ttxweb` не заменит CTA на обычную ссылку и не добавит свои
robots/sitemap, авторитет между доменами распределяется слабее. Запрос
зафиксирован в локальном `TTXWEB_SYNC.md`; этот frontend не изменяет
соседний сервис.

## Проверка

```bash
curl -fsS -o /dev/null -w '%{http_code}\n' https://vpn.twentur.com/
curl -fsS https://vpn.twentur.com/robots.txt
curl -fsS https://vpn.twentur.com/sitemap.xml
curl -fsS -A 'Googlebot' https://vpn.twentur.com/pricing | grep -o '<meta name="robots"[^>]*>'
curl -fsS -A 'YandexBot' https://vpn.twentur.com/terms | grep -o '<meta name="robots"[^>]*>'
curl -sS -o /dev/null -w '%{http_code} %{redirect_url}\n' https://vpn.twentur.com/faq
```

Ожидается: публичные страницы, включая `/terms` и `/privacy`, — `200` и
`index, follow`; `/faq` и `/news` без сессии перенаправляют на
`/login?next=...`; `/login`, `/dashboard`, `/admin` и авторизованные
`/faq`/`/news` — `noindex`; sitemap содержит только публичные URL и не
содержит `/faq`, `/news`; robots и sitemap доступны без сессии и Turnstile.
После изменения кода и деплоя нужно проверить production отдельно:
development-проверки не подтверждают production deployment.
