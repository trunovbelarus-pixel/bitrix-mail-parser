import os
import imaplib
import email
import re
import requests
import html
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

    # Ищем ВСЕ непрочитанные письма, чтобы обойти баги фильтров IMAP
    status, messages = mail.search(None, 'UNSEEN')
    if status != "OK" or not messages[0]:
        mail.logout()
        return 0, ["Нет новых непрочитанных писем в ящике"]

    leads_created = 0
    logs = [] # Сюда будем собирать подробный отчет

    for num in messages[0].split():
        status, data = mail.fetch(num, "(RFC822)")
        if status != "OK": continue
            
        msg = email.message_from_bytes(data[0][1])
        
        # Фильтруем по отправителю
        sender = msg.get("From", "").lower()
        if "trunov-hair.by" not in sender:
            continue

        raw_subject = msg.get("Subject", "Новая заявка с сайта")
        decoded_parts = decode_header(raw_subject)
        lead_title = ""
        for part, encoding in decoded_parts:
            if isinstance(part, bytes):
                lead_title += part.decode(encoding or "utf-8", errors="ignore")
            else:
                lead_title += part

        # Умный парсинг тела письма (с поддержкой HTML)
        body = ""
        if msg.is_multipart():
            for part in msg.walk():
                content_type = part.get_content_type()
                if content_type == "text/plain":
                    body = part.get_payload(decode=True).decode('utf-8', errors='ignore')
                    break
                elif content_type == "text/html":
                    html_body = part.get_payload(decode=True).decode('utf-8', errors='ignore')
                    body = re.sub(r'<[^>]+>', ' ', html_body) # Удаляем HTML теги
                    body = html.unescape(body)
        else:
            body = msg.get_payload(decode=True).decode('utf-8', errors='ignore')
            if msg.get_content_type() == "text/html":
                body = re.sub(r'<[^>]+>', ' ', body)
                body = html.unescape(body)

        if not body.strip():
            logs.append(f"Пропущено: Письмо '{lead_title}' не содержит текста.")
            continue

        # Парсим поля
        name_match = re.search(r"Имя:\s*([^\n\r<]+)", body, re.IGNORECASE)
        phone_match = re.search(r"Телефон:\s*([^\n\r<]+)", body, re.IGNORECASE)
        email_match = re.search(r"(?:E-mail|Email|Почта):\s*([^\n\r<]+)", body, re.IGNORECASE)

        client_name = name_match.group(1).strip() if name_match else "Без имени"
        client_phone = phone_match.group(1).strip() if phone_match else ""
        client_email = email_match.group(1).strip() if email_match else ""

        client_comment = body.strip().replace('\n', '<br>')

        payload = {
            "fields": {
                "TITLE": lead_title.strip() if lead_title else "Заявка с сайта",
                "NAME": client_name,
                "COMMENTS": client_comment,
                "SOURCE_ID": "WEB"
            }
        }

        if client_phone:
            payload["fields"]["PHONE"] = [{"VALUE": client_phone, "VALUE_TYPE": "WORK"}]
        if client_email:
            payload["fields"]["EMAIL"] = [{"VALUE": client_email, "VALUE_TYPE": "WORK"}]

        # Отправляем в Битрикс24
        response = requests.post(B24_WEBHOOK, json=payload)
        
        # Логируем каждый шаг и каждую ошибку Битрикса
        if response.status_code in [200, 201]:
            try:
                res_json = response.json()
                if "error" in res_json:
                    logs.append(f"Ошибка API Битрикс ({client_name}): {res_json.get('error_description', res_json)}")
                else:
                    mail.store(num, '+FLAGS', '\\Seen') # Помечаем прочитанным
                    leads_created += 1
                    logs.append(f"УСПЕХ: Лид '{client_name}' создан (ID: {res_json.get('result')})")
            except:
                mail.store(num, '+FLAGS', '\\Seen')
                leads_created += 1
                logs.append(f"УСПЕХ: Лид '{client_name}' создан")
        else:
            logs.append(f"Критическая ошибка {response.status_code} ({client_name}): {response.text}")

    mail.logout()
    return leads_created, logs

@app.route('/run-parser', methods=['GET'])
def trigger_parser():
    try:
        count, logs = parse_and_create_leads()
        return jsonify({"status": "success", "leads_created": count, "details": logs}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

if __name__ == "__main__":
    app.run(host='0.0.0.0', port=int(os.environ.get("PORT", 10000)))
