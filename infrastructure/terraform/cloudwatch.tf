resource "aws_cloudwatch_log_group" "api" {
  name              = var.log_group_name
  retention_in_days = var.log_retention_days

  tags = {
    Project     = var.project_name
    Environment = var.environment
  }
}

resource "aws_cloudwatch_query_definition" "inference_latency" {
  name = "${var.project_name}/Inference Latency"

  log_group_names = [
    aws_cloudwatch_log_group.api.name
  ]

  query_string = <<-QUERY
    fields @timestamp, duration_ms
    | filter event = "model_inference"
    | stats
        count(*) as predictions,
        avg(duration_ms) as avg_latency_ms,
        max(duration_ms) as max_latency_ms,
        pct(duration_ms, 50) as p50_latency_ms,
        pct(duration_ms, 95) as p95_latency_ms,
        pct(duration_ms, 99) as p99_latency_ms
      by bin(5m)
  QUERY
}

resource "aws_cloudwatch_query_definition" "api_latency" {
  name = "${var.project_name}/API Latency"

  log_group_names = [
    aws_cloudwatch_log_group.api.name
  ]

  query_string = <<-QUERY
    fields @timestamp, method, path, duration_ms
    | filter event = "http_request"
    | stats
        count(*) as requests,
        avg(duration_ms) as avg_latency_ms,
        pct(duration_ms, 95) as p95_latency_ms,
        pct(duration_ms, 99) as p99_latency_ms
      by bin(5m), method, path
  QUERY
}

resource "aws_cloudwatch_query_definition" "request_volume" {
  name = "${var.project_name}/Request Volume"

  log_group_names = [
    aws_cloudwatch_log_group.api.name
  ]

  query_string = <<-QUERY
    fields @timestamp, method, path
    | filter event = "http_request"
    | stats count(*) as requests by bin(5m), method, path
  QUERY
}

resource "aws_cloudwatch_query_definition" "http_errors" {
  name = "${var.project_name}/HTTP Errors"

  log_group_names = [
    aws_cloudwatch_log_group.api.name
  ]

  query_string = <<-QUERY
    fields @timestamp, method, path, status_code, duration_ms, exception
    | filter event = "http_request" and status_code >= 400
    | sort @timestamp desc
    | limit 100
  QUERY
}