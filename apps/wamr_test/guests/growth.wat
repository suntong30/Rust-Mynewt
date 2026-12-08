(module
  (memory 0 1)
  (func (export "grow") (result i32) (memory.grow (i32.const 1)))
  (func (export "last_byte") (result i32) (i32.load8_u (i32.const 65535))))
