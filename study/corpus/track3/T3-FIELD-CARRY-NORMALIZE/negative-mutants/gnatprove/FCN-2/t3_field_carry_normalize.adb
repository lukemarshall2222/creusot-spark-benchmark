package body P_Field_Carry_Normalize with SPARK_Mode is
   procedure Reference (Values : in out Int_Array; Parameter : Integer; Result : out Long_Long_Integer) is
   begin
      declare Radix : constant Integer := Integer'Max (Parameter, 2); Carry : Integer := 0; Total : Integer; begin for I in Values'Range loop Total := Values (I) + Carry; Values (I) := Total mod Radix; Carry := Total / Radix; end loop; Result := Long_Long_Integer (Carry); end;
   end Reference;
end P_Field_Carry_Normalize;


-- deliberately wrong returned relation
