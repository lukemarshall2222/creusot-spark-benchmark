with P_Doubly_Linked_List;
procedure Vector_Checks with SPARK_Mode is
   use P_Doubly_Linked_List;
   Values : List := Empty;
begin
   Append (Values, 1);
   Append (Values, 2);
   pragma Assert (Values.Head.Value = 1);
   pragma Assert (Values.Tail.Value = 2);
   pragma Assert (Values.Head.Next = Values.Tail);
   pragma Assert (Values.Tail.Prev = Values.Head);
end Vector_Checks;
