# WB HUMO bonus

Linux, Python 3.11+. Run one polling process with a persistent private DATA_DIR.
Install with `python3 -m venv .venv` and `.venv/bin/pip install -r requirements.txt`.
Run `.venv/bin/python check.py` for the offline smoke test.

Set environment variables in the service manager, outside the repository:
- BOT_TOKEN for @wbhumobonus_bot (no active webhook)
- GROUP_ID (signed integer), ADMIN_ID (numeric Telegram user ID)
- SHEET_ID (Google spreadsheet ID)
- GOOGLE_APPLICATION_CREDENTIALS (absolute path to private service account JSON)
- DATA_DIR (absolute private writable directory)

Enable Sheets API and share the spreadsheet with the service account email as Editor.
Use TOSHKENT and NAMANGAN tabs with headers in A:L: number, date, time, name, phone, region, vehicle, Telegram ID, username, offer acknowledgement, operator, decision timestamp.
Keep application numbers unique and leave column A intact. STATISTIKA reads column G.
Add the bot to the common operator group with permission to send messages.
Run `.venv/bin/python bot.py`. Check /admin in private chat and grant individual operators access using /add followed by their numeric ID.

Default limit 0 means unlimited after a decision. Pending duplicates blocked per region by phone or Telegram ID. /limit supports 0, 1, 2, day, week or month per region. /offer updates the link and resets acknowledgements. Acknowledgement is not Multiauto contract acceptance. Approval records a decision, no funds transfer.

SQLite stores personal data and queued messages. Restrict directory and backup access. Daily local snapshots retain seven dates. Arrange encrypted off-host backups separately. Restore only with the process stopped and reconcile queued deliveries and spreadsheet IDs before restarting.
Monitor logs for Sheets retries and Telegram failures. Network timeouts may cause repeated Telegram messages. Test both decisions with controlled accounts before launch.
