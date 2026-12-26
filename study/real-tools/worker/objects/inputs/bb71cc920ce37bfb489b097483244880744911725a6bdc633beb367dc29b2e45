with P_Mutate_While_Iterating;
procedure Vector_Checks with SPARK_Mode is
   Values : P_Mutate_While_Iterating.Int_Array (0 .. 2) := (3, 1, 2);
   Result : Long_Long_Integer;
begin
   P_Mutate_While_Iterating.Reference (Values, 4, Result);
   pragma Assert (Result in Long_Long_Integer'Range);
end Vector_Checks;
