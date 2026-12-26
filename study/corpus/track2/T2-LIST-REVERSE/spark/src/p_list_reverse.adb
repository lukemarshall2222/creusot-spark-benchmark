package body P_List_Reverse with SPARK_Mode is
   procedure Reverse_List (Head : in out List_Access) is
      Previous : List_Access := null;
      Current  : List_Access := Head;
      Following : List_Access;
   begin
      Head := null;
      while Current /= null loop
         pragma Loop_Variant (Decreases => Length (Current)); -- SPARK-LR-4 / LR-4
         Following := Current.Next;
         Current.Next := Previous;
         Previous := Current;
         Current := Following;
      end loop;
      Head := Previous;
   end Reverse_List;
end P_List_Reverse;
