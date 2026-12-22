package body P_Bst_Insert with SPARK_Mode is
   procedure Reference (Values : in out Int_Array; Parameter : Integer; Result : out Long_Long_Integer) is
   begin
      if Values'Length > 0 then declare I : Integer := Values'Last; begin while I > Values'First and then Values (I - 1) > Parameter loop Values (I) := Values (I - 1); I := I - 1; end loop; Values (I) := Parameter; end; end if;
      Result := 0; for I in Values'Range loop Result := Result + Long_Long_Integer (Values (I)); end loop;
   end Reference;
end P_Bst_Insert;


-- deliberately wrong returned relation
