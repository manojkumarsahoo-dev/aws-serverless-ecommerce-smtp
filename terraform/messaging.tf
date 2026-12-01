resource "aws_cloudwatch_event_bus" "shop" {
  name = "${local.name}-bus"
}

resource "aws_sqs_queue" "orders_dlq" {
  name                      = "${local.name}-orders-dlq"
  message_retention_seconds = 1209600
}

resource "aws_sqs_queue" "orders" {
  name                       = "${local.name}-orders"
  visibility_timeout_seconds = 60 # must be >= Lambda timeout
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.orders_dlq.arn
    maxReceiveCount     = 3
  })
}

resource "aws_cloudwatch_event_rule" "checkout" {
  name           = "${local.name}-checkout"
  event_bus_name = aws_cloudwatch_event_bus.shop.name
  event_pattern = jsonencode({
    source        = ["shop.cart"]
    "detail-type" = ["CheckoutRequested"]
  })
}

resource "aws_cloudwatch_event_target" "checkout_sqs" {
  rule           = aws_cloudwatch_event_rule.checkout.name
  event_bus_name = aws_cloudwatch_event_bus.shop.name
  target_id      = "orders-queue"
  arn            = aws_sqs_queue.orders.arn
}

resource "aws_sqs_queue_policy" "orders" {
  queue_url = aws_sqs_queue.orders.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "events.amazonaws.com" }
      Action    = "sqs:SendMessage"
      Resource  = aws_sqs_queue.orders.arn
      Condition = { ArnEquals = { "aws:SourceArn" = aws_cloudwatch_event_rule.checkout.arn } }
    }]
  })
}

# Second target on the same rule: order confirmation email
resource "aws_cloudwatch_event_target" "checkout_notifier" {
  rule           = aws_cloudwatch_event_rule.checkout.name
  event_bus_name = aws_cloudwatch_event_bus.shop.name
  target_id      = "notifier"
  arn            = aws_lambda_function.notifier.arn
}

resource "aws_lambda_permission" "events_notifier" {
  statement_id  = "AllowEventBridge"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.notifier.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.checkout.arn
}
