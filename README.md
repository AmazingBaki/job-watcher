# Job Watcher

A lightweight, zero-dependency Python bot that monitors job listings and delivers instant Telegram notifications. Ready for Docker and Railway deployment.

## Features

- **Zero External Dependencies:** Built purely on the Python standard library.
- **Telegram Alerts:** Sends formatted notifications for new matching job postings via Bot API (`bot.py`, `job_watcher.py`).
- **Cloud & Container Ready:** Includes `Dockerfile`, `Procfile`, and `railway.json` for one-click deployment.

## Quick Start

1. Clone the repository:
   ```bash
   git clone https://github.com/AmazingBaki/job-watcher.git
   cd job-watcher
   ```

2. Create `config.json` from the example template:
   ```bash
   cp config.example.json config.json
   ```
   Fill in your `telegram_bot_token` and `telegram_chat_id`.

3. Run the watcher:
   ```bash
   python bot.py
   ```

### Running with Docker

```bash
docker build -t job-watcher .
docker run --rm -v "$(pwd)/config.json:/app/config.json" job-watcher
```

## License

Licensed under the [MIT License](LICENSE).
