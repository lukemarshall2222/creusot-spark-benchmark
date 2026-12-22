package body P_Mutate_While_Iterating with SPARK_Mode is
   procedure Reference (Values : in out Int_Array; Parameter : Integer; Result : out Long_Long_Integer) is
   begin
      for I in Values'Range loop Values (I) := Values (I) + Parameter; end loop;
      Result := 0; for I in Values'Range loop Result := Result + Long_Long_Integer (Values (I)); end loop;
   end Reference;
end P_Mutate_While_Iterating;


-- deliberately wrong returned relation
