package body P_Doubly_Linked_List with SPARK_Mode is
   procedure Reference (Values : in out Int_Array; Parameter : Integer; Result : out Long_Long_Integer) is
   begin
      if Values'Length > 0 then for I in Values'Range loop Values (I) := (if I = Values'First then -1 else I - 1) + (if I = Values'Last then -1 else I + 1); end loop; end if;
      Result := 0; for I in Values'Range loop Result := Result + Long_Long_Integer (Values (I)); end loop;
   end Reference;
end P_Doubly_Linked_List;


-- deliberately wrong returned relation
