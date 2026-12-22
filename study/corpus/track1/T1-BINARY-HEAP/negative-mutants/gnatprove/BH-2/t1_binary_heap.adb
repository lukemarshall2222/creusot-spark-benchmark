package body P_Binary_Heap with SPARK_Mode is
   procedure Reference (Values : in out Int_Array; Parameter : Integer; Result : out Long_Long_Integer) is
   begin
      if Values'Length = 0 then Result := Long_Long_Integer (Parameter); return; end if;
      Values (Values'Last) := Parameter;
      declare I : Integer := Values'Last; P : Integer; T : Integer; begin
         while I > Values'First loop P := Values'First + (I - Values'First - 1) / 2; exit when Values (P) >= Values (I); T := Values (P); Values (P) := Values (I); Values (I) := T; I := P; end loop;
      end;
      Result := Long_Long_Integer (Values (Values'First));
   end Reference;
end P_Binary_Heap;


-- deliberately wrong returned relation
