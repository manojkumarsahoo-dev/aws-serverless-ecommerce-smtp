# Non-secret settings. Terraform loads this file automatically.
# Edit the values below, commit, and push. The SMTP password is NOT here:
# it stays a GitHub secret named SMTP_PASSWORD.

alarm_email     = "you@example.com"          # receives CloudWatch alarm emails
smtp_host       = "smtp.gmail.com"           # or email-smtp.us-east-1.amazonaws.com
smtp_port       = 587                        # 587 (STARTTLS) or 465 (SSL)
smtp_username   = "you@gmail.com"
smtp_from_email = "you@gmail.com"

# Optional: only these email domains may sign up (empty = any domain)
signup_allowed_domains = []
