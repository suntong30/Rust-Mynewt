(module
  (import "mynewt" "uptime_us" (func $now (result i64)))
  (func (export "now") (result i64) (call $now)))
