with P_Message_Decoder;
procedure Vector_Checks with SPARK_Mode is
   Values : P_Message_Decoder.Int_Array (0 .. 2) := (3, 1, 2);
   Result : Long_Long_Integer;
begin
   P_Message_Decoder.Reference (Values, 4, Result);
   pragma Assert (Result in Long_Long_Integer'Range);
end Vector_Checks;
