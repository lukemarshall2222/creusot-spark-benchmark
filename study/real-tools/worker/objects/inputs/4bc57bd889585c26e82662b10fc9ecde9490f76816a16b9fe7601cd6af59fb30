with P_Bounded_Integer_Parse;
procedure Vector_Checks with SPARK_Mode is
   Values : P_Bounded_Integer_Parse.Int_Array (0 .. 2) := (3, 1, 2);
   Result : Long_Long_Integer;
begin
   P_Bounded_Integer_Parse.Reference (Values, 4, Result);
   pragma Assert (Result in Long_Long_Integer'Range);
end Vector_Checks;
