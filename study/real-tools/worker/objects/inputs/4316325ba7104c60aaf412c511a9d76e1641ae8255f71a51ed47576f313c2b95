package body P_Mutate_While_Iterating with SPARK_Mode is
   procedure Add_All (Head : access Node; Amount : Integer) is
      Cursor : access Node := Head;
   begin
      while Cursor /= null loop
         pragma Loop_Variant (Decreases => Length (Cursor)); -- SPARK-MWI-4 / MWI-4
         Cursor.Value := Cursor.Value + Amount;
         Cursor := Cursor.Next;
      end loop;
   end Add_All;
end P_Mutate_While_Iterating;
