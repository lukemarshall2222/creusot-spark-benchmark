package Probe with SPARK_Mode is
   function Increment (Value : Integer) return Integer
     with Pre  => Value < Integer'Last,
          Post => Increment'Result = Value + 1;
end Probe;
