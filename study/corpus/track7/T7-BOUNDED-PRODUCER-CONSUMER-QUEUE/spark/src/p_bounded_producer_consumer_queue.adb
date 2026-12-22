package body P_Bounded_Producer_Consumer_Queue with SPARK_Mode is
   procedure Reference (Values : in out Int_Array; Parameter : Integer; Result : out Long_Long_Integer) is
   begin
      declare Count : Integer := 0; Capacity : constant Integer := Integer'Max (Parameter, 1); begin for I in Values'Range loop if Values (I) > 0 and then Count < Capacity then Count := Count + 1; elsif Values (I) <= 0 and then Count > 0 then Count := Count - 1; end if; end loop; Result := Long_Long_Integer (Count); end;
   end Reference;
end P_Bounded_Producer_Consumer_Queue;
