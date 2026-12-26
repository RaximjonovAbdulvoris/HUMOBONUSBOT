# WB HUMO BONUS • V2

Existing Contabo V1 systemd installation: run upgrade.sh as root. Do not overwrite bot.py alone. Fresh setup only: deploy.sh. Python 3.11+ with SQLite serialize/deserialize, venv, systemd, curl and flock. Both scripts pin the reviewed application commit. Test first with python check.py and python migration_test.py. Simulated Telegram errors are expected.

Existing V2: run install_plate.sh as root. Requires a matching previous release and M1 = Davlat raqami in each regional sheet. The driver enters a plate before selecting a region. Old applications keep blank plates. Admin sends a voice note in private chat and replies to it with /voice. Use /novoice to detach. The bot sends the voice note after successful offer delivery, including manual offer views.

## Update and recovery

Upgrade stages a dedicated Python environment before stopping V1. It locks the upgrade, copies the old DB after stopping, checks database integrity, counts and settings, tests the bot identity and makes an encrypted V2 snapshot. Staging failures restart V1. Service drop-in /etc/systemd/system/humobonusbot.service.d/v2.conf selects V2. Check systemctl status humobonusbot and journalctl -u humobonusbot. Do not overwrite a live V2 database or run two instances.

V1 database and its old snapshots remain in /var/lib/humobonusbot as rollback files and may contain plaintext. Keep restricted. After validation move them into protected offline storage. If V2 has NEVER processed updates, stop the service, move v2.conf outside the drop-in directory, systemctl daemon-reload and start humobonusbot. After any V2 traffic, do not restart stale V1. Reconcile records and payments first. No automatic rollback after cutover.

Live DB and seven local daily encrypted backups: /var/lib/humobonusbot/v2. Store an independent secure copy of /etc/humobonusbot/bonus.key separately from backups. Never regenerate it for an existing DB. Backup contents use Fernet, live names, phones, usernames, queued payloads and audit detail use field encryption. IDs, statuses, times and routing metadata remain searchable. Telegram and Sheets receive readable data.

For off-host copies mount dedicated private remote storage, writable by humobonusbot. Configure systemctl edit humobonusbot with [Service], Environment=BACKUP_MOUNT=/mnt/humobonus and ReadWritePaths=/mnt/humobonus on separate lines. Restart after mounting. Hourly copy of latest daily snapshot. Configure independent retention on remote storage. No external transfer without this setting.

Offline recovery: python restore.py /path/to/bonus.key /path/to/backup-YYYY-MM-DD.fernet /new/offline-dir. Never point at live data. Compare applications, highest ID, pending jobs, Telegram update offset and external payments before starting a restored copy. Duplicate messages are possible after network failures.

## Controls

/admin opens controls. /find #0001 or /find +998XXXXXXXXX shows review and payment actions. A payment mark only records an external payment. Unpaid decisions can be reopened. Reopening an approval clears A:M of its matching Sheets row after identity checks. Do not sort or edit bot-owned rows while syncing. A collision triggers an alert and retry, not an overwrite. Approved rows are rechecked periodically; the sheet is not a payment ledger. /audit and /ops show recent activity and operator counts. /backup requests a checked local snapshot within a minute. /edit changes the driver's name for future requests. /sticker as a reply to a normal sticker sets the greeting; /nosticker disables it. Custom emoji use Telegram packs with standard fallback.

Set environment variables in the service manager, outside the repository:
- BOT_TOKEN for @wbhumobonus_bot (no active webhook)
- GROUP_ID (signed integer), ADMIN_ID (numeric Telegram user ID)
- SHEET_ID (Google spreadsheet ID)
- GOOGLE_APPLICATION_CREDENTIALS (absolute path to private service account JSON)
- DATA_DIR (absolute private writable directory)

Enable Sheets API and share the spreadsheet with the service account email as Editor.
Use TOSHKENT and NAMANGAN tabs with headers in A:L: number, date, time, name, phone, region, vehicle, Telegram ID, username, offer acknowledgement, operator, decision timestamp, vehicle plate.
Keep application numbers unique and leave column A intact. STATISTIKA reads column G.
Add the bot to the common operator group with permission to send messages.
Run `.venv/bin/python bot.py`. Check /admin in private chat and grant individual operators access using /add followed by their numeric ID.

Default limit 0 means unlimited after a decision. Pending duplicates blocked per region by phone or Telegram ID. /limit supports 0, 1, 2, day, week or month per region. /offer updates the link and resets acknowledgements. Acknowledgement is not Multiauto contract acceptance. Approval records a decision, no funds transfer.

