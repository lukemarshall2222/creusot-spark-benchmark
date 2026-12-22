package body P_Bounded_Integer_Parse with SPARK_Mode is
   procedure Reference (Values : in out Int_Array; Parameter : Integer; Result : out Long_Long_Integer) is
   begin
      Result := 0; for I in Values'Range loop if Values (I) not in 48 .. 57 then Result := -1; return; end if; Result := Result * 10 + Long_Long_Integer (Values (I) - 48); end loop;
   end Reference;
end P_Bounded_Integer_Parse;


-- deliberately wrong returned relation
