# Сайт фотографа Юлии Карелиной (my82.ru)

Веб-приложение на **Flask**, работающее по схеме **Nginx + Gunicorn (gevent)**.

## Архитектура и расположение файлов на сервере
* **Nginx** (порты `80`, `443`) — принимает внешний трафик, обеспечивает HTTPS, отдаёт статику (`/static/`) напрямую с кешированием и защищает бэкенд от флуда.
* **Gunicorn** (`127.0.0.1:8000`, 3 воркера `gevent`) — обрабатывает маршруты Flask (`app.py`).
* **Папка проекта:** `/root/testflaskProject/`
* **Виртуальное окружение Python:** `/root/testflaskProject/venv/`
* **Сервис автозапуска Gunicorn:** `/etc/systemd/system/testflaskProjecthttps.service`
* **Конфигурация Nginx:** `/etc/nginx/sites-available/my82.ru` (активна через `/etc/nginx/sites-enabled/my82.ru`)

---

## Полезные команды на сервере (SSH)

### Управление сервисами
```bash
# Перезапустить приложение после изменения app.py или шаблонов
systemctl restart testflaskProjecthttps.service

# Проверить статус Gunicorn и Nginx
systemctl status testflaskProjecthttps.service
systemctl status nginx

# Проверить конфиг Nginx и перезагрузить без обрыва соединений
nginx -t && systemctl reload nginx
```

### Обновление проекта из Git
```bash
cd /root/testflaskProject
git pull
/root/testflaskProject/venv/bin/python -m py_compile app.py && systemctl restart testflaskProjecthttps.service
```

### Просмотр логов в реальном времени
```bash
# Логи посещений Nginx (с реальными IP клиентов)
tail -f /var/log/nginx/access.log

# Логи ошибок Nginx
tail -f /var/log/nginx/error.log

# Логи работы Flask / Gunicorn
journalctl -u testflaskProjecthttps.service -f
```

### Проверка автообновления SSL-сертификата
```bash
certbot renew --nginx --dry-run
```

---

## Статистика посещений фотопроектов и галерей (`stats.py`)

Скрипт `/root/testflaskProject/stats.py` анализирует логи Nginx и показывает, какие папки в `/photoprojects/` и `/gallery/` открывали клиенты, а какие ещё никто не смотрел.

### Примеры запуска
```bash
cd /root/testflaskProject

# Общая таблица по всем папкам за всё время
./stats.py

# Детальный отчёт по конкретной папке (IP, устройства, время первого и последнего визита)
./stats.py 73-08-Iwanna

# Статистика начиная с определённой даты
./stats.py --from 18.12.2026

# Статистика за конкретный период дат
./stats.py --from 10.12.2026 --to 18.12.2026

# Детали по папке за период
./stats.py 73-08-Iwanna --from 18.12.2026

# Временно добавить свой IP на один запуск
./stats.py --ignore-ip 1.2.3.4

# Вывести встроенную справку
./stats.py --help
```

### Обозначения в таблице
* **`(!)`** — папку ещё не открывал ни один живой посетитель (`Люди = 0`).
* **`Люди`** — уникальные IP реальных устройств (`iPhone`, `iPad`, `Android`, `Windows`, `Mac`, `Linux`).
* **`Другое`** — уникальные IP с нестандартным `User-Agent`.
* **`Мои`** — уникальные IP из списка `IGNORE_IPS` в начале `stats.py`.
* **`Боты`** — поисковые роботы и превью-боты мессенджеров (Google, Яндекс, Telegram, VK, WhatsApp).
* **`Всего IP`** — сумма всех уникальных посетителей (`Люди + Другое + Мои + Боты`).
* **`Открытий`** — общее количество загрузок страницы.

> **Примечание для Windows / PyCharm:** При редактировании `stats.py` используйте окончание строк **LF** (Unix), чтобы скрипт запускался на Linux без ошибок. Если после `git pull` пропадут права на запуск, выполните `chmod +x /root/testflaskProject/stats.py`.
