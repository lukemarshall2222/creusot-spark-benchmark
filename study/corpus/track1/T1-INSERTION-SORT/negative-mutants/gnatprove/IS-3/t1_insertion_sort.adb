package body P_Insertion_Sort with SPARK_Mode is
   procedure Reference (Values : in out Int_Array; Parameter : Integer; Result : out Long_Long_Integer) is
   begin
      for I in Values'First + 1 .. Values'Last loop
         declare Key : constant Integer := Values (I); J : Integer := I; begin
            while J > Values'First and then Values (J - 1) > Key loop Values (J) := Values (J - 1); J := J - 1; end loop;
            Values (J) := Key;
         end;
      end loop;
      Result := 0; for I in Values'Range loop Result := Result + Long_Long_Integer (Values (I)); end loop;
   end Reference;
end P_Insertion_Sort;


-- deliberately wrong returned relation
