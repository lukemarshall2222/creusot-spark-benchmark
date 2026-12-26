with P_Ring_Buffer;
procedure Vector_Checks with SPARK_Mode is
   Values : P_Ring_Buffer.Int_Array (0 .. 2) := (3, 1, 2);
   Result : Long_Long_Integer;
begin
   P_Ring_Buffer.Reference (Values, 4, Result);
   pragma Assert (Result in Long_Long_Integer'Range);
end Vector_Checks;
