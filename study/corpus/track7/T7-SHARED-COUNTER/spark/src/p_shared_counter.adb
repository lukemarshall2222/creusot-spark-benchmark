package body P_Shared_Counter with SPARK_Mode is
   procedure Reference (Values : in out Int_Array; Parameter : Integer; Result : out Long_Long_Integer) is
   begin
      Result := Long_Long_Integer (Parameter); for I in Values'Range loop Result := Result + Long_Long_Integer (Values (I)); end loop;
   end Reference;
end P_Shared_Counter;
