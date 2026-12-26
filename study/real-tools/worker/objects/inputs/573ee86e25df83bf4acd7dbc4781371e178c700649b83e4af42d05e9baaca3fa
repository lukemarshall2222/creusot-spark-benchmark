with P_Mutate_While_Iterating;
procedure Vector_Checks with SPARK_Mode is
   use P_Mutate_While_Iterating;
   Empty : List_Access := null;
   Values : List_Access := new Node'(-3, new Node'(0, new Node'(8, null)));
begin
   Add_All (Empty, 7);
   pragma Assert (Empty = null);
   Add_All (Values, 4);
   pragma Assert (Values.Value = 1);
   pragma Assert (Values.Next.Value = 4);
   pragma Assert (Values.Next.Next.Value = 12);
end Vector_Checks;
