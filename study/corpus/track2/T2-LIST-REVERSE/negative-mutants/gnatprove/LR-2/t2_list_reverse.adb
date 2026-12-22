package body P_List_Reverse with SPARK_Mode is
   procedure Reference (Values : in out Int_Array; Parameter : Integer; Result : out Long_Long_Integer) is
   begin
      if Values'Length > 1 then declare L : Integer := Values'First; R : Integer := Values'Last; T : Integer; begin while L < R loop T := Values (L); Values (L) := Values (R); Values (R) := T; L := L + 1; R := R - 1; end loop; end; end if;
      Result := 0; for I in Values'Range loop Result := Result + Long_Long_Integer (I - Values'First + 1) * Long_Long_Integer (Values (I)); end loop;
   end Reference;
end P_List_Reverse;


-- deliberately wrong returned relation
