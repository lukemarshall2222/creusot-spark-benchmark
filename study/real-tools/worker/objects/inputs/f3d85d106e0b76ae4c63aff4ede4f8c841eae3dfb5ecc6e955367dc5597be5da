with P_List_Reverse;
procedure Vector_Checks with SPARK_Mode is
   use P_List_Reverse;
   Empty : List_Access := null;
   One   : List_Access := new Node'(1, null);
   Many  : List_Access := new Node'(1, new Node'(2, new Node'(3, null)));
begin
   Reverse_List (Empty);
   pragma Assert (Empty = null);
   Reverse_List (One);
   pragma Assert (Length (One) = 1 and then One.Value = 1);
   Reverse_List (Many);
   pragma Assert (Length (Many) = 3);
   pragma Assert (Many.Value = 3);
   pragma Assert (Many.Next.Value = 2);
   pragma Assert (Many.Next.Next.Value = 1);
end Vector_Checks;
