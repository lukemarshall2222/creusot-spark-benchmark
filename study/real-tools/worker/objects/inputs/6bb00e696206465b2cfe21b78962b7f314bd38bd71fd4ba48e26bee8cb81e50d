package body P_Doubly_Linked_List with SPARK_Mode is
   procedure Append (Target : in out List; Value : Integer) is
      Added : Node_Access := new Node'(Value => Value, Next => null, Prev => Target.Tail);
   begin
      if Target.Tail = null then
         Target.Head := Added;
      else
         Target.Tail.Next := Added;
      end if;
      Target.Tail := Added;
   end Append;
end P_Doubly_Linked_List;
