package body P_Return_Mutable_Reference with SPARK_Mode is
   function Mutable_Element
     (Head : access Node; Position : Positive) return access Integer is
   begin
      if Position = 1 then
         return Head.Value'Access;
      else
         return Mutable_Element (Head.Next, Position - 1);
      end if;
   end Mutable_Element;
end P_Return_Mutable_Reference;
