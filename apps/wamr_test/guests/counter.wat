(module
  (memory 1 2)
  (func (export "step") (param i32) (result i32)
    (i32.store (i32.const 0) (i32.add (i32.load (i32.const 0)) (local.get 0)))
    (i32.load (i32.const 0)))
  (func (export "grow") (result i32) (memory.grow (i32.const 1)))
  (func (export "stop") unreachable)
  (func (export "read") (param i32) (result i32) (i32.load (local.get 0)))
  (func (export "loop") (loop $again (br $again))))
