package body P_Return_Mutable_Reference with SPARK_Mode is
   procedure Reference (Values : in out Int_Array; Parameter : Integer; Result : out Long_Long_Integer) is
   begin
      if Values'Length > 0 then declare I : constant Integer := Values'First + abs (Parameter rem Values'Length); begin Values (I) := Parameter; end; end if;
      Result := 0; for I in Values'Range loop Result := Result + Long_Long_Integer (Values (I)); end loop;
   end Reference;
end P_Return_Mutable_Reference;


-- deliberately wrong returned relation
