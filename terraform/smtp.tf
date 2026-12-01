# SMTP password lives in SSM Parameter Store (SecureString), not in Lambda env vars.
# Note: the value also ends up in the Terraform state (S3 bucket) - keep that bucket private.
resource "aws_ssm_parameter" "smtp_password" {
  name  = "/${local.name}/smtp/password"
  type  = "SecureString"
  value = var.smtp_password
}
