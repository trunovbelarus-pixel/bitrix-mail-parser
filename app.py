import os
import imaplib
import email
import re
import requests
from flask import Flask, jsonify
from email.header import decode_header

app = Flask(__name__)

EMAIL_USER = os.environ.get("EMAIL_USER", "trunovbelarus@gmail.com")
EMAIL_PASS = os.environ.get("EMAIL_PASS")
B24_WEBHOOK = os.environ.get("B24_WEBHOOK")

def parse_and_create_leads():
    mail = imaplib.IMAP4_SSL("imap.gmail.com")
    mail.login(EMAIL_USER, EMAIL_PASS)
    mail.select("inbox")

    status, messages = mail.search(None, '(UNSEEN FROM "noreply@trunov-hair.by")')
    if status != "OK" or not messages[0]:
        mail.logout()
        return 0

    leads_created = 0
    for num in messages[0].split():
        status, data = mail.fetch(num, "(RFC822)")
        if status != "OK": continue
            
        msg = email.message_from_bytes(data[0][1])
        
        # Декодируем тему письма, чтобы использовать её как название Лида
        raw_subject = msg.get("Subject", "Новая заявка с сайта")
        decoded_parts = decode_header(raw_subject)
        lead_title = ""
        for part, encoding in decoded_parts:
            if isinstance(part, bytes):
                lead_title += part.decode(encoding or "utf-8", errors="ignore")
            else:
                lead_title += part

        body = ""
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_type() == "text/plain":
                    body = part.get_payload(decode=True).decode('utf-8', errors='ignore')
                    break
        else:
            body = msg.get_payload(decode=True).decode('utf-8', errors='ignore')

        name_match = re.search(r"Имя:\s*(.*)", body)
        phone_match = re.search(r"Телефон:\s*([\+\d]+)", body)
        msg_match = re.search(r"Сообщение:\s*([\s\S]*)", body)

        payload = {
            "fields": {
                "TITLE": lead_title.strip() if lead_title else "Заявка с сайта",
                "NAME": name_match.group(1).strip() if name_match else "",
                "PHONE": [{"VALUE": phone_match.group(1).strip() if phone_match else "", "VALUE_TYPE": "WORK"}],
                "COMMENTS": msg_match.group(1).strip() if msg_match else "",
                "SOURCE_ID": "WEB"
            }
        }

        response = requests.post(B24_WEBHOOK, json=payload)
        if response.status_code == 200:
            mail.store(num, '+FLAGS', '\\Seen')
            leads_created += 1

    mail.logout()
    return leads_created

@app.route('/run-parser', methods=['GET'])
def trigger_parser():
    try:
        count = parse_and_create_leads()
        return jsonify({"status": "success", "leads_created": count}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

if __name__ == "__main__":
    app.run(host='0.0.0.0', port=int(os.environ.get("PORT", 10000)))
