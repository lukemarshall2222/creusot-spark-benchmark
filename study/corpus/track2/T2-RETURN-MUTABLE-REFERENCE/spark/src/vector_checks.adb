with P_Return_Mutable_Reference;
procedure Vector_Checks with SPARK_Mode is
   use P_Return_Mutable_Reference;
   Values : List_Access := new Node'(1, new Node'(2, new Node'(3, null)));
   Slot : access Integer;
begin
   Slot := Mutable_Element (Values, 2);
   Slot.all := 20;
   pragma Assert (Values.Value = 1);
   pragma Assert (Values.Next.Value = 20);
   pragma Assert (Values.Next.Next.Value = 3);
end Vector_Checks;
